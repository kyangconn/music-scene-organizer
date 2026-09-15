package tags

import (
	"errors"
	"path/filepath"
	"testing"
)

func TestReadFLACTags(t *testing.T) {
	got, err := Read(filepath.Join("testdata", "tagged.flac"))
	if err != nil {
		t.Fatalf("Read() = %v, want nil", err)
	}

	if got.Title != "Test Title" {
		t.Errorf("Title = %q, want Test Title", got.Title)
	}
	if got.Artist != "Test Artist" {
		t.Errorf("Artist = %q, want Test Artist", got.Artist)
	}
	if got.Album != "Test Album" {
		t.Errorf("Album = %q, want Test Album", got.Album)
	}
	if got.AlbumArtist != "Test Album Artist" {
		t.Errorf("AlbumArtist = %q, want Test Album Artist", got.AlbumArtist)
	}
	if len(got.Genres) != 1 || got.Genres[0] != "Ambient" {
		t.Errorf("Genres = %v, want [Ambient]", got.Genres)
	}
	if got.Year != 2021 {
		t.Errorf("Year = %d, want 2021", got.Year)
	}
	if got.Track != 3 || got.TrackTotal != 12 {
		t.Errorf("Track = %d/%d, want 3/12", got.Track, got.TrackTotal)
	}
	if got.FileType != "FLAC" {
		t.Errorf("FileType = %q, want FLAC", got.FileType)
	}
}

func TestReadMP3TagsKeepsRawGenreValue(t *testing.T) {
	got, err := Read(filepath.Join("testdata", "tagged.mp3"))
	if err != nil {
		t.Fatalf("Read() = %v, want nil", err)
	}

	if got.Artist != "Test Artist" || got.Album != "Test Album" {
		t.Errorf("Artist/Album = %q/%q, want Test Artist/Test Album", got.Artist, got.Album)
	}
	if got.Year != 2019 {
		t.Errorf("Year = %d, want 2019", got.Year)
	}
	// The value is reported exactly as stored: splitting belongs to the
	// layers that interpret it.
	if len(got.Genres) != 1 || got.Genres[0] != "Chillout/Ambient" {
		t.Errorf("Genres = %v, want the unsplit [Chillout/Ambient]", got.Genres)
	}
}

func TestReadReportsFilesWithoutTags(t *testing.T) {
	_, err := Read(filepath.Join("testdata", "untagged.mp3"))
	if !errors.Is(err, ErrNoTags) {
		t.Fatalf("Read() = %v, want ErrNoTags", err)
	}
}

func TestReadReportsUnreadableFile(t *testing.T) {
	_, err := Read(filepath.Join("testdata", "does-not-exist.mp3"))
	if err == nil {
		t.Fatal("Read() = nil, want an error")
	}
	if errors.Is(err, ErrNoTags) {
		t.Errorf("Read() = %v, want a read failure rather than ErrNoTags", err)
	}
}

func TestGenreValuesPrefersRawFrames(t *testing.T) {
	raw := map[string]interface{}{
		"genre":  []string{"Ambient", " Chillout "},
		"artist": "Someone",
	}
	got := genreValues(raw, "ignored")
	if len(got) != 2 || got[0] != "Ambient" || got[1] != "Chillout" {
		t.Errorf("genreValues() = %v, want [Ambient Chillout]", got)
	}
}

func TestGenreValuesFallsBackToLibraryValue(t *testing.T) {
	if got := genreValues(nil, "Trance"); len(got) != 1 || got[0] != "Trance" {
		t.Errorf("genreValues() = %v, want [Trance]", got)
	}
	// Numeric ID3v1 genre codes carry no name and are dropped.
	if got := genreValues(nil, "(17)"); len(got) != 0 {
		t.Errorf("genreValues() = %v, want none for a numeric code", got)
	}
}

func TestParseYear(t *testing.T) {
	tests := []struct {
		in   string
		want int
	}{
		{in: "2019", want: 2019},
		{in: "2019-03-02", want: 2019},
		{in: "2019/03", want: 2019},
		{in: "", want: 0},
		{in: "19", want: 0},
		{in: "not-a-year", want: 0},
	}
	for _, test := range tests {
		if got := parseYear(test.in); got != test.want {
			t.Errorf("parseYear(%q) = %d, want %d", test.in, got, test.want)
		}
	}
}

func TestParsePair(t *testing.T) {
	tests := []struct {
		in         string
		wantNumber int
		wantTotal  int
	}{
		{in: "3", wantNumber: 3},
		{in: "3/12", wantNumber: 3, wantTotal: 12},
		{in: "3 of 12", wantNumber: 3, wantTotal: 12},
		{in: "3-12", wantNumber: 3, wantTotal: 12},
		{in: "", wantNumber: 0},
		{in: "bonus", wantNumber: 0},
	}
	for _, test := range tests {
		number, total := parsePair(test.in)
		if number != test.wantNumber || total != test.wantTotal {
			t.Errorf("parsePair(%q) = %d/%d, want %d/%d",
				test.in, number, total, test.wantNumber, test.wantTotal)
		}
	}
}

func TestPairFromRawRecoversSlashForm(t *testing.T) {
	raw := map[string]interface{}{"tracknumber": []string{"3/12"}}
	number, total := pairFromRaw(raw, 0, []string{"tracknumber", "track"}, []string{"tracktotal"})
	if number != 3 || total != 12 {
		t.Errorf("pairFromRaw() = %d/%d, want 3/12", number, total)
	}
}

func TestPairFromRawUsesSeparateTotalFrame(t *testing.T) {
	raw := map[string]interface{}{
		"TRACKNUMBER": "5",
		"TOTALTRACKS": "20",
	}
	number, total := pairFromRaw(raw, 0, []string{"tracknumber"}, []string{"tracktotal", "totaltracks"})
	if number != 5 || total != 20 {
		t.Errorf("pairFromRaw() = %d/%d, want 5/20", number, total)
	}
}

func TestNormalizeKeyFoldsSpellings(t *testing.T) {
	for _, key := range []string{"MusicBrainz Album Id", "MUSICBRAINZ_ALBUMID", "musicbrainz-albumid"} {
		if got := normalizeKey(key); got != "musicbrainzalbumid" {
			t.Errorf("normalizeKey(%q) = %q, want musicbrainzalbumid", key, got)
		}
	}
}
