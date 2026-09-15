package cli

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fixture copies a tagged audio file from the tags package test data. The CLI
// test needs real files because it exercises the whole chain: walk, read tags,
// aggregate.
func fixture(t *testing.T, name string) string {
	t.Helper()
	source, err := os.Open(filepath.Join("..", "tags", "testdata", name))
	if err != nil {
		t.Fatalf("open fixture %s: %v", name, err)
	}
	defer func() { _ = source.Close() }()

	target := filepath.Join(t.TempDir(), name)
	destination, err := os.Create(target)
	if err != nil {
		t.Fatalf("create %s: %v", target, err)
	}
	defer func() { _ = destination.Close() }()
	if _, err := io.Copy(destination, source); err != nil {
		t.Fatalf("copy fixture %s: %v", name, err)
	}
	return target
}

func TestRunStatsAggregatesTagCoverage(t *testing.T) {
	root := t.TempDir()
	for _, name := range []string{"tagged.flac", "tagged.mp3"} {
		source := fixture(t, name)
		if err := os.Rename(source, filepath.Join(root, name)); err != nil {
			t.Fatalf("place fixture %s: %v", name, err)
		}
	}
	path := writeConfigFile(t, "roots:\n  - path: "+root+"\nscan:\n  min_file_age_seconds: 0\n")

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"stats", "--config", path, "--json"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}

	var report struct {
		Tracks     int `json:"tracks"`
		Tagged     int `json:"tagged"`
		WithGenre  int `json:"with_genre"`
		WithArtist int `json:"with_artist"`
		Genres     []struct {
			Value string `json:"Value"`
			Count int    `json:"Count"`
		} `json:"genres"`
	}
	if err := json.Unmarshal(stdout.Bytes(), &report); err != nil {
		t.Fatalf("decode report: %v\n%s", err, stdout.String())
	}

	if report.Tracks != 2 || report.Tagged != 2 {
		t.Errorf("tracks/tagged = %d/%d, want 2/2", report.Tracks, report.Tagged)
	}
	if report.WithGenre != 2 || report.WithArtist != 2 {
		t.Errorf("with_genre/with_artist = %d/%d, want 2/2", report.WithGenre, report.WithArtist)
	}
	// "Ambient" from the FLAC and "Chillout/Ambient" from the MP3 fold together.
	var ambient int
	for _, genre := range report.Genres {
		if strings.EqualFold(genre.Value, "Ambient") {
			ambient = genre.Count
		}
	}
	if ambient != 2 {
		t.Errorf("genres = %+v, want Ambient counted twice", report.Genres)
	}
}

func TestRunStatsHumanReportShowsCoverage(t *testing.T) {
	root := t.TempDir()
	source := fixture(t, "tagged.flac")
	if err := os.Rename(source, filepath.Join(root, "tagged.flac")); err != nil {
		t.Fatalf("place fixture: %v", err)
	}
	path := writeConfigFile(t, "roots:\n  - path: "+root+"\nscan:\n  min_file_age_seconds: 0\n")

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"stats", "--config", path}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}

	out := stdout.String()
	for _, want := range []string{"Library statistics", "tracks", "with genre", "Top genres", "Ambient"} {
		if !strings.Contains(out, want) {
			t.Errorf("output does not contain %q:\n%s", want, out)
		}
	}
}

func TestRunStatsRejectsNegativeTop(t *testing.T) {
	path := writeConfigFile(t, "roots: []\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"stats", "--config", path, "--top", "-1"}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for a negative --top")
	}
	if !strings.Contains(err.Error(), "--top") {
		t.Errorf("error = %q, want it to name the flag", err)
	}
}
