// Package scan discovers audio files under configured roots.
//
// It is strictly read-only: nothing below a root is created, moved, rewritten,
// or deleted. Directories that cannot be read are reported as issues instead of
// aborting the walk, so one bad subtree does not hide the rest of a library.
package scan

import (
	"context"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// Root is one controlled directory to scan.
type Root struct {
	// Path is used as given; relative paths are resolved against the process
	// working directory by the operating system calls.
	Path string

	// Recursive includes subdirectories.
	Recursive bool
}

// Options is the resolved input for one scan.
type Options struct {
	Roots []Root

	// Extensions are the accepted file extensions, compared case-insensitively.
	Extensions []string

	// FollowSymlinks descends into symlinked directories and accepts symlinked
	// files. Off by default so a scan cannot leave its roots by accident.
	FollowSymlinks bool

	// MinFileAge skips files modified more recently than this. It keeps a
	// library that is still being copied from being scanned half-written.
	MinFileAge time.Duration

	// Now is the clock used for the MinFileAge comparison. It defaults to
	// time.Now and exists so tests can pin the reference time.
	Now func() time.Time
}

// Track is one discovered audio file.
type Track struct {
	Path    string
	Root    string
	Size    int64
	ModTime time.Time
}

// Issue is a non-fatal problem found while walking: an unreadable directory or
// a file whose metadata could not be read.
type Issue struct {
	Path string
	Err  error
}

// Result is what one scan produced.
type Result struct {
	Tracks []Track
	Issues []Issue

	// SkippedTooRecent counts files that matched an extension but were newer
	// than Options.MinFileAge.
	SkippedTooRecent int
}

// ValidateRoots reports roots that cannot be used at all: missing, or not a
// directory. Problems found deeper in the tree are collected as issues by Run
// instead, so a single unreadable subdirectory does not fail the whole scan.
func ValidateRoots(roots []Root) error {
	for _, root := range roots {
		info, err := os.Stat(root.Path)
		if err != nil {
			return fmt.Errorf("scan root %s: %w", root.Path, err)
		}
		if !info.IsDir() {
			return fmt.Errorf("scan root %s: not a directory", root.Path)
		}
	}
	return nil
}

// Run walks every root and returns the discovered tracks sorted by path.
//
// A cancelled context stops the walk and returns ctx.Err() together with the
// partial result, so callers can decide whether to keep what was found.
func Run(ctx context.Context, opts Options) (Result, error) {
	if opts.Now == nil {
		opts.Now = time.Now
	}
	w := &walker{
		opts:    opts,
		exts:    extensionSet(opts.Extensions),
		now:     opts.Now(),
		visited: make(map[string]struct{}),
	}

	for _, root := range opts.Roots {
		if err := ctx.Err(); err != nil {
			return w.result, err
		}
		w.walkRoot(ctx, root)
	}

	sort.Slice(w.result.Tracks, func(i, j int) bool {
		return w.result.Tracks[i].Path < w.result.Tracks[j].Path
	})
	return w.result, ctx.Err()
}

// extensionSet normalizes the configured extensions into a lookup set.
func extensionSet(extensions []string) map[string]struct{} {
	set := make(map[string]struct{}, len(extensions))
	for _, ext := range extensions {
		ext = strings.ToLower(strings.TrimSpace(ext))
		if ext == "" {
			continue
		}
		if !strings.HasPrefix(ext, ".") {
			ext = "." + ext
		}
		set[ext] = struct{}{}
	}
	return set
}

type walker struct {
	opts    Options
	exts    map[string]struct{}
	now     time.Time
	visited map[string]struct{}
	result  Result
}

func (w *walker) walkRoot(ctx context.Context, root Root) {
	info, err := os.Stat(root.Path)
	switch {
	case err != nil:
		w.addIssue(root.Path, err)
		return
	case !info.IsDir():
		w.addIssue(root.Path, fmt.Errorf("not a directory"))
		return
	}

	if root.Recursive {
		w.walkTree(ctx, root, root.Path)
		return
	}
	w.walkFlat(ctx, root, root.Path)
}

// walkFlat reads one directory without descending into subdirectories.
func (w *walker) walkFlat(ctx context.Context, root Root, dir string) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		w.addIssue(dir, err)
		return
	}
	for _, entry := range entries {
		if ctx.Err() != nil {
			return
		}
		w.consider(ctx, root, filepath.Join(dir, entry.Name()), entry)
	}
}

// walkTree reads a directory and descends into its subdirectories.
func (w *walker) walkTree(ctx context.Context, root Root, dir string) {
	if !w.enterDir(dir) {
		return
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		w.addIssue(dir, err)
		return
	}
	for _, entry := range entries {
		if ctx.Err() != nil {
			return
		}
		w.consider(ctx, root, filepath.Join(dir, entry.Name()), entry)
	}
}

// enterDir records that a directory has been visited and reports whether it
// should be walked. The guard only matters when symlinks are followed, where
// the same directory can be reached through several paths.
func (w *walker) enterDir(dir string) bool {
	if !w.opts.FollowSymlinks {
		return true
	}
	resolved, err := filepath.EvalSymlinks(dir)
	if err != nil {
		w.addIssue(dir, err)
		return false
	}
	resolved, err = filepath.Abs(resolved)
	if err != nil {
		w.addIssue(dir, err)
		return false
	}
	if _, seen := w.visited[resolved]; seen {
		return false
	}
	w.visited[resolved] = struct{}{}
	return true
}

func (w *walker) consider(ctx context.Context, root Root, path string, entry fs.DirEntry) {
	name := entry.Name()

	if entry.IsDir() {
		if root.Recursive {
			w.walkTree(ctx, root, path)
		}
		return
	}

	if entry.Type()&fs.ModeSymlink != 0 {
		if !w.opts.FollowSymlinks {
			return
		}
		target, err := os.Stat(path)
		if err != nil {
			w.addIssue(path, err)
			return
		}
		if target.IsDir() {
			if root.Recursive {
				w.walkTree(ctx, root, path)
			}
			return
		}
		w.addFile(root, path, name, target)
		return
	}

	info, err := entry.Info()
	if err != nil {
		w.addIssue(path, err)
		return
	}
	w.addFile(root, path, name, info)
}

func (w *walker) addFile(root Root, path, name string, info fs.FileInfo) {
	// Only regular files: device nodes, sockets, and FIFOs are never audio
	// sources and must not be opened.
	if !info.Mode().IsRegular() {
		return
	}
	if !w.accepts(name) {
		return
	}
	if w.opts.MinFileAge > 0 && w.now.Sub(info.ModTime()) < w.opts.MinFileAge {
		w.result.SkippedTooRecent++
		return
	}
	w.result.Tracks = append(w.result.Tracks, Track{
		Path:    path,
		Root:    root.Path,
		Size:    info.Size(),
		ModTime: info.ModTime(),
	})
}

func (w *walker) accepts(name string) bool {
	_, ok := w.exts[strings.ToLower(filepath.Ext(name))]
	return ok
}

func (w *walker) addIssue(path string, err error) {
	w.result.Issues = append(w.result.Issues, Issue{Path: path, Err: err})
}
