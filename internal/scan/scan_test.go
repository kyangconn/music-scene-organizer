package scan

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

var testExtensions = []string{".mp3", ".flac"}

func TestRunFindsAudioFilesRecursively(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "album", "a.mp3"), 10)
	writeFile(t, filepath.Join(root, "album", "b.FLAC"), 20)
	writeFile(t, filepath.Join(root, "album", "notes.txt"), 5)
	writeFile(t, filepath.Join(root, "cover.jpg"), 5)
	writeFile(t, filepath.Join(root, "top.mp3"), 30)

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: testExtensions,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Issues) != 0 {
		t.Fatalf("Issues = %v, want none", result.Issues)
	}

	want := []string{
		filepath.Join(root, "album", "a.mp3"),
		filepath.Join(root, "album", "b.FLAC"),
		filepath.Join(root, "top.mp3"),
	}
	if len(result.Tracks) != len(want) {
		t.Fatalf("found %d tracks, want %d: %+v", len(result.Tracks), len(want), result.Tracks)
	}
	for i, path := range want {
		if result.Tracks[i].Path != path {
			t.Errorf("Tracks[%d].Path = %q, want %q", i, result.Tracks[i].Path, path)
		}
		if result.Tracks[i].Root != root {
			t.Errorf("Tracks[%d].Root = %q, want %q", i, result.Tracks[i].Root, root)
		}
	}
	if result.Tracks[0].Size != 10 {
		t.Errorf("Tracks[0].Size = %d, want 10", result.Tracks[0].Size)
	}
}

func TestRunHonoursNonRecursiveRoot(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "top.mp3"), 10)
	writeFile(t, filepath.Join(root, "album", "nested.mp3"), 10)

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: false}},
		Extensions: testExtensions,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 {
		t.Fatalf("found %d tracks, want only the top-level one: %+v", len(result.Tracks), result.Tracks)
	}
	if got := filepath.Base(result.Tracks[0].Path); got != "top.mp3" {
		t.Errorf("track = %q, want top.mp3", got)
	}
}

func TestRunSkipsFilesNewerThanMinFileAge(t *testing.T) {
	root := t.TempDir()
	settled := filepath.Join(root, "settled.mp3")
	writeFile(t, settled, 10)
	writeFile(t, filepath.Join(root, "incoming.mp3"), 10)
	old := time.Now().Add(-2 * time.Hour)
	if err := os.Chtimes(settled, old, old); err != nil {
		t.Fatalf("set modification time: %v", err)
	}

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: testExtensions,
		MinFileAge: time.Hour,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 || result.Tracks[0].Path != settled {
		t.Fatalf("Tracks = %+v, want only %s", result.Tracks, settled)
	}
	if result.SkippedTooRecent != 1 {
		t.Errorf("SkippedTooRecent = %d, want 1", result.SkippedTooRecent)
	}
}

func TestRunReportsUnreadableDirectoryAsIssue(t *testing.T) {
	if os.Geteuid() == 0 {
		t.Skip("running as root: directory permissions are not enforced")
	}
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "ok.mp3"), 10)
	blocked := filepath.Join(root, "blocked")
	if err := os.Mkdir(blocked, 0o000); err != nil {
		t.Fatalf("create blocked directory: %v", err)
	}
	t.Cleanup(func() { _ = os.Chmod(blocked, 0o700) })

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: testExtensions,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 {
		t.Errorf("found %d tracks, want the readable one to survive: %+v", len(result.Tracks), result.Tracks)
	}
	if len(result.Issues) != 1 {
		t.Fatalf("Issues = %v, want one entry for the blocked directory", result.Issues)
	}
	if result.Issues[0].Path != blocked {
		t.Errorf("issue path = %q, want %q", result.Issues[0].Path, blocked)
	}
}

func TestRunIgnoresSymlinksByDefault(t *testing.T) {
	root := t.TempDir()
	outside := t.TempDir()
	writeFile(t, filepath.Join(outside, "linked.mp3"), 10)
	linkDir(t, filepath.Join(outside, "linked.mp3"), filepath.Join(root, "linked.mp3"))

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: testExtensions,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 0 {
		t.Errorf("Tracks = %+v, want none while symlinks are not followed", result.Tracks)
	}
}

func TestRunFollowsSymlinksWhenEnabled(t *testing.T) {
	root := t.TempDir()
	outside := t.TempDir()
	writeFile(t, filepath.Join(outside, "linked.mp3"), 10)
	linkDir(t, outside, filepath.Join(root, "linked"))

	result, err := Run(context.Background(), Options{
		Roots:          []Root{{Path: root, Recursive: true}},
		Extensions:     testExtensions,
		FollowSymlinks: true,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 {
		t.Fatalf("Tracks = %+v, want the file behind the symlink", result.Tracks)
	}
	if got := filepath.Base(result.Tracks[0].Path); got != "linked.mp3" {
		t.Errorf("track = %q, want linked.mp3", got)
	}
}

func TestRunDoesNotLoopOnSymlinkCycles(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "track.mp3"), 10)
	linkDir(t, root, filepath.Join(root, "loop"))

	result, err := Run(context.Background(), Options{
		Roots:          []Root{{Path: root, Recursive: true}},
		Extensions:     testExtensions,
		FollowSymlinks: true,
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 {
		t.Errorf("Tracks = %+v, want the track exactly once", result.Tracks)
	}
}

func TestRunStopsOnCancelledContext(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "track.mp3"), 10)

	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	_, err := Run(ctx, Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: testExtensions,
	})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("Run() = %v, want context.Canceled", err)
	}
}

func TestRunNormalizesConfiguredExtensions(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "track.mp3"), 10)

	result, err := Run(context.Background(), Options{
		Roots:      []Root{{Path: root, Recursive: true}},
		Extensions: []string{" MP3 ", "flac"},
	})
	if err != nil {
		t.Fatalf("Run() = %v, want nil", err)
	}
	if len(result.Tracks) != 1 {
		t.Errorf("Tracks = %+v, want the .mp3 file to match", result.Tracks)
	}
}

func TestValidateRoots(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "not-a-dir.txt")
	writeFile(t, file, 1)

	tests := []struct {
		name    string
		root    Root
		wantErr bool
	}{
		{name: "directory", root: Root{Path: dir}},
		{name: "missing", root: Root{Path: filepath.Join(dir, "absent")}, wantErr: true},
		{name: "not a directory", root: Root{Path: file}, wantErr: true},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			err := ValidateRoots([]Root{test.root})
			if test.wantErr && err == nil {
				t.Error("ValidateRoots() = nil, want an error")
			}
			if !test.wantErr && err != nil {
				t.Errorf("ValidateRoots() = %v, want nil", err)
			}
		})
	}
}

func writeFile(t *testing.T, path string, size int) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		t.Fatalf("create directory for %s: %v", path, err)
	}
	if err := os.WriteFile(path, make([]byte, size), 0o600); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}

func linkDir(t *testing.T, target, link string) {
	t.Helper()
	if err := os.Symlink(target, link); err != nil {
		t.Skipf("symlinks are unavailable: %v", err)
	}
}
