// Package stats aggregates library-wide statistics from embedded tags.
//
// It answers the question a library owner asks first: what is actually in here?
// The aggregation is deliberately literal — genre values are counted as stored,
// only split on the separators taggers commonly use and folded case-insensitively
// for counting while the original spelling is displayed. Mapping free-form
// values onto canonical genres is a separate concern.
package stats

import (
	"context"
	"errors"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"

	"github.com/kyangconn/music-scene-organizer/internal/tags"
)

// Options is the resolved input for one aggregation run.
type Options struct {
	// Paths are the audio files to inspect.
	Paths []string

	// Workers is the number of concurrent tag readers. Zero picks a default.
	Workers int

	// Top limits how many entries each distribution keeps. Zero keeps all.
	Top int

	// Read is the tag reader. It defaults to tags.Read and is injectable so
	// the aggregation can be tested without audio files.
	Read func(path string) (tags.Tags, error)
}

// ValueCount is one entry of a distribution.
type ValueCount struct {
	// Value is the spelling seen first, in the order the files were read.
	Value string
	Count int
}

// Issue is one file whose tags could not be read.
type Issue struct {
	Path string
	Err  error
}

// Report is the aggregated picture of a library.
type Report struct {
	Tracks int

	// Tagged counts files whose tags were read successfully.
	Tagged int

	// NoTags counts readable files that carry no embedded metadata.
	NoTags int

	// Unreadable counts files that could not be opened or parsed.
	Unreadable int

	WithGenre  int
	WithArtist int
	WithAlbum  int
	WithTitle  int
	WithYear   int

	// The distinct counts describe the whole library and are independent of
	// Options.Top, which only truncates the printed distributions.
	DistinctGenres  int
	DistinctArtists int
	DistinctAlbums  int

	Genres  []ValueCount
	Artists []ValueCount
	Years   []ValueCount

	Issues []Issue
}

// Collect reads the tags of every path and aggregates them.
//
// A file that cannot be read is counted and recorded as an issue; it never
// aborts the run, because one broken file must not hide a whole library.
func Collect(ctx context.Context, opts Options) (Report, error) {
	if opts.Read == nil {
		opts.Read = tags.Read
	}
	if opts.Workers <= 0 {
		opts.Workers = defaultWorkers()
	}
	if opts.Workers > len(opts.Paths) && len(opts.Paths) > 0 {
		opts.Workers = len(opts.Paths)
	}

	results := make(chan result)
	var producers sync.WaitGroup

	jobs := make(chan string)
	for i := 0; i < opts.Workers; i++ {
		producers.Add(1)
		go func() {
			defer producers.Done()
			for path := range jobs {
				read, err := opts.Read(path)
				select {
				case results <- result{path: path, tags: read, err: err}:
				case <-ctx.Done():
					return
				}
			}
		}()
	}

	go func() {
		defer close(jobs)
		for _, path := range opts.Paths {
			select {
			case jobs <- path:
			case <-ctx.Done():
				return
			}
		}
	}()

	go func() {
		producers.Wait()
		close(results)
	}()

	collector := newCollector()
	for item := range results {
		collector.add(item)
	}
	if err := ctx.Err(); err != nil {
		return collector.snapshot(opts.Top), err
	}
	return collector.snapshot(opts.Top), nil
}

func defaultWorkers() int {
	workers := runtime.NumCPU()
	if workers > 8 {
		workers = 8
	}
	if workers < 1 {
		workers = 1
	}
	return workers
}

type result struct {
	path string
	tags tags.Tags
	err  error
}

// collector accumulates results. Folding is case-insensitive but the first
// spelling seen wins, so the report mirrors what the files actually say.
type collector struct {
	report  Report
	genres  map[string]*ValueCount
	artists map[string]*ValueCount
	albums  map[string]*ValueCount
	years   map[string]*ValueCount
}

func newCollector() *collector {
	return &collector{
		genres:  make(map[string]*ValueCount),
		artists: make(map[string]*ValueCount),
		albums:  make(map[string]*ValueCount),
		years:   make(map[string]*ValueCount),
	}
}

func (c *collector) add(item result) {
	c.report.Tracks++

	switch {
	case errors.Is(item.err, tags.ErrNoTags):
		c.report.NoTags++
		return
	case item.err != nil:
		c.report.Unreadable++
		c.report.Issues = append(c.report.Issues, Issue{Path: item.path, Err: item.err})
		return
	}

	c.report.Tagged++
	if item.tags.Artist != "" {
		c.report.WithArtist++
	}
	if item.tags.Album != "" {
		c.report.WithAlbum++
		c.bump(c.albums, item.tags.Album)
	}
	if item.tags.Title != "" {
		c.report.WithTitle++
	}
	if item.tags.Year != 0 {
		c.report.WithYear++
		c.bump(c.years, strconv.Itoa(item.tags.Year))
	}

	genres := splitGenres(item.tags.Genres)
	if len(genres) > 0 {
		c.report.WithGenre++
	}
	for _, genre := range genres {
		c.bump(c.genres, genre)
	}
	if item.tags.Artist != "" {
		c.bump(c.artists, item.tags.Artist)
	}
}

// splitGenres expands the separators taggers commonly use for multiple values.
// Space-separated lists ("Electronic Synth-Pop Synthwave") are intentionally
// left alone: guessing there would merge and split real names alike.
func splitGenres(values []string) []string {
	var genres []string
	seen := make(map[string]struct{}, len(values))
	for _, value := range values {
		for _, part := range strings.FieldsFunc(value, func(r rune) bool {
			return r == '/' || r == ';' || r == '\\' || r == '|'
		}) {
			part = strings.TrimSpace(part)
			if part == "" {
				continue
			}
			folded := strings.ToLower(part)
			if _, ok := seen[folded]; ok {
				continue
			}
			seen[folded] = struct{}{}
			genres = append(genres, part)
		}
	}
	return genres
}

func (c *collector) bump(distribution map[string]*ValueCount, value string) {
	key := strings.ToLower(value)
	entry, ok := distribution[key]
	if !ok {
		entry = &ValueCount{Value: value}
		distribution[key] = entry
	}
	entry.Count++
}

func (c *collector) snapshot(top int) Report {
	report := c.report
	report.DistinctGenres = len(c.genres)
	report.DistinctArtists = len(c.artists)
	report.DistinctAlbums = len(c.albums)
	report.Genres = ranked(c.genres, top)
	report.Artists = ranked(c.artists, top)
	report.Years = ranked(c.years, top)
	sort.Slice(report.Issues, func(i, j int) bool {
		return report.Issues[i].Path < report.Issues[j].Path
	})
	return report
}

// ranked turns a distribution into a list sorted by count, then value.
func ranked(distribution map[string]*ValueCount, top int) []ValueCount {
	entries := make([]ValueCount, 0, len(distribution))
	for _, entry := range distribution {
		entries = append(entries, *entry)
	}
	sort.Slice(entries, func(i, j int) bool {
		if entries[i].Count != entries[j].Count {
			return entries[i].Count > entries[j].Count
		}
		return entries[i].Value < entries[j].Value
	})
	if top > 0 && len(entries) > top {
		entries = entries[:top]
	}
	return entries
}
