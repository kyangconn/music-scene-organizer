package stats

import (
	"context"
	"errors"
	"testing"

	"github.com/kyangconn/music-scene-organizer/internal/tags"
)

// fakeReader returns canned tags per path, so aggregation can be tested without
// audio files.
func fakeReader(byPath map[string]tags.Tags, failures map[string]error) func(string) (tags.Tags, error) {
	return func(path string) (tags.Tags, error) {
		if err, ok := failures[path]; ok {
			return tags.Tags{}, err
		}
		return byPath[path], nil
	}
}

func TestCollectAggregatesCoverage(t *testing.T) {
	paths := []string{"a.flac", "b.mp3", "c.mp3", "d.flac"}
	opts := Options{
		Paths: paths,
		Read: fakeReader(
			map[string]tags.Tags{
				"a.flac": {Artist: "Artist One", Album: "Album A", Title: "One", Genres: []string{"Ambient"}, Year: 2020},
				"b.mp3":  {Artist: "Artist Two", Album: "Album A", Title: "Two", Genres: []string{"Chillout/Ambient"}, Year: 2020},
				"c.mp3":  {Artist: "Artist One", Album: "Album B", Title: "Three", Genres: []string{"ambient"}},
			},
			map[string]error{"d.flac": tags.ErrNoTags},
		),
	}

	report, err := Collect(context.Background(), opts)
	if err != nil {
		t.Fatalf("Collect() = %v, want nil", err)
	}

	if report.Tracks != 4 {
		t.Errorf("Tracks = %d, want 4", report.Tracks)
	}
	if report.Tagged != 3 {
		t.Errorf("Tagged = %d, want 3", report.Tagged)
	}
	if report.NoTags != 1 {
		t.Errorf("NoTags = %d, want 1", report.NoTags)
	}
	if report.Unreadable != 0 {
		t.Errorf("Unreadable = %d, want 0", report.Unreadable)
	}
	if report.WithGenre != 3 {
		t.Errorf("WithGenre = %d, want 3", report.WithGenre)
	}
	if report.DistinctArtists != 2 {
		t.Errorf("DistinctArtists = %d, want 2", report.DistinctArtists)
	}
	if report.DistinctAlbums != 2 {
		t.Errorf("DistinctAlbums = %d, want 2", report.DistinctAlbums)
	}
	if report.WithYear != 2 {
		t.Errorf("WithYear = %d, want 2", report.WithYear)
	}
}

func TestCollectFoldsGenreSpellingsCaseInsensitively(t *testing.T) {
	opts := Options{
		Paths: []string{"a.mp3", "b.mp3", "c.mp3"},
		Read: fakeReader(map[string]tags.Tags{
			"a.mp3": {Genres: []string{"Ambient"}},
			"b.mp3": {Genres: []string{"ambient"}},
			"c.mp3": {Genres: []string{"Chillout/Ambient"}},
		}, nil),
	}

	report, err := Collect(context.Background(), opts)
	if err != nil {
		t.Fatalf("Collect() = %v, want nil", err)
	}

	if len(report.Genres) != 2 {
		t.Fatalf("Genres = %+v, want two entries", report.Genres)
	}
	if report.Genres[0].Value != "Ambient" || report.Genres[0].Count != 3 {
		t.Errorf("Genres[0] = %+v, want Ambient counted 3 times", report.Genres[0])
	}
	if report.Genres[1].Value != "Chillout" || report.Genres[1].Count != 1 {
		t.Errorf("Genres[1] = %+v, want the split Chillout", report.Genres[1])
	}
}

func TestCollectRecordsUnreadableFilesWithoutAborting(t *testing.T) {
	opts := Options{
		Paths: []string{"broken.mp3", "ok.mp3"},
		Read: fakeReader(map[string]tags.Tags{
			"ok.mp3": {Artist: "Someone"},
		}, map[string]error{
			"broken.mp3": errors.New("permission denied"),
		}),
	}

	report, err := Collect(context.Background(), opts)
	if err != nil {
		t.Fatalf("Collect() = %v, want nil", err)
	}
	if report.Unreadable != 1 {
		t.Errorf("Unreadable = %d, want 1", report.Unreadable)
	}
	if report.Tagged != 1 {
		t.Errorf("Tagged = %d, want the readable file to survive", report.Tagged)
	}
	if len(report.Issues) != 1 || report.Issues[0].Path != "broken.mp3" {
		t.Errorf("Issues = %+v, want one entry for broken.mp3", report.Issues)
	}
}

func TestCollectHonoursTopLimit(t *testing.T) {
	paths := make([]string, 0, 5)
	byPath := make(map[string]tags.Tags, 5)
	for _, genre := range []string{"A", "B", "C", "D", "E"} {
		path := genre + ".mp3"
		paths = append(paths, path)
		byPath[path] = tags.Tags{Genres: []string{genre}}
	}

	report, err := Collect(context.Background(), Options{Paths: paths, Read: fakeReader(byPath, nil), Top: 3})
	if err != nil {
		t.Fatalf("Collect() = %v, want nil", err)
	}
	if len(report.Genres) != 3 {
		t.Errorf("Genres = %+v, want only the top 3", report.Genres)
	}
	if report.DistinctGenres != 5 {
		t.Errorf("DistinctGenres = %d, want the full count of 5: Top must only truncate the list",
			report.DistinctGenres)
	}
	if report.WithGenre != 5 {
		t.Errorf("WithGenre = %d, want the coverage to stay complete", report.WithGenre)
	}
}

func TestCollectStopsOnCancelledContext(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	_, err := Collect(ctx, Options{Paths: []string{"a.mp3"}, Read: fakeReader(nil, nil)})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("Collect() = %v, want context.Canceled", err)
	}
}
