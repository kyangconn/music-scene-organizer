// Package tags reads the embedded metadata of audio files.
//
// It only reads: files are opened read-only and never rewritten. Values are
// reported as the file stores them; interpreting free-form values (splitting
// "Chillout/Ambient", folding spelling variants, mapping aliases) belongs to the
// layers that consume them, so the raw tag stays available.
package tags

import (
	"errors"
	"fmt"
	"os"
	"strconv"
	"strings"

	"github.com/dhowden/tag"
)

// ErrNoTags reports that a file was readable but carries no embedded metadata.
var ErrNoTags = errors.New("no embedded tags")

// Tags is the embedded metadata mso consumes.
type Tags struct {
	Title       string
	Artist      string
	Album       string
	AlbumArtist string

	// Genres holds the raw genre values, in file order and unsplit.
	Genres []string

	Year       int
	Track      int
	TrackTotal int
	Disc       int
	DiscTotal  int

	// Format and FileType describe where the tags came from, for example
	// "VORBIS" / "FLAC" or "ID3v2.3" / "MP3".
	Format   string
	FileType string
}

// Read extracts the embedded tags of one audio file. It returns ErrNoTags when
// the file is readable but has no tags, and a wrapped error when the file
// cannot be opened or parsed at all.
func Read(path string) (Tags, error) {
	file, err := os.Open(path)
	if err != nil {
		return Tags{}, err
	}
	defer func() { _ = file.Close() }()

	metadata, err := tag.ReadFrom(file)
	if err != nil {
		if errors.Is(err, tag.ErrNoTagsFound) {
			return Tags{}, ErrNoTags
		}
		return Tags{}, fmt.Errorf("read tags from %s: %w", path, err)
	}

	track, trackTotal := metadata.Track()
	disc, discTotal := metadata.Disc()
	raw := metadata.Raw()

	// Some formats store "3/12" in one frame; the library's plain integer
	// parsing drops those, so recover them from the raw frames.
	if track == 0 {
		track, trackTotal = pairFromRaw(raw, trackTotal,
			[]string{"tracknumber", "track", "trck"},
			[]string{"tracktotal", "totaltracks"},
		)
	}
	if disc == 0 {
		disc, discTotal = pairFromRaw(raw, discTotal,
			[]string{"discnumber", "disc", "disk", "tpos"},
			[]string{"disctotal", "totaldiscs"},
		)
	}

	result := Tags{
		Title:       clean(metadata.Title()),
		Artist:      clean(metadata.Artist()),
		Album:       clean(metadata.Album()),
		AlbumArtist: clean(metadata.AlbumArtist()),
		Genres:      genreValues(raw, metadata.Genre()),
		Year:        metadata.Year(),
		Track:       track,
		TrackTotal:  trackTotal,
		Disc:        disc,
		DiscTotal:   discTotal,
		Format:      string(metadata.Format()),
		FileType:    string(metadata.FileType()),
	}
	if result.Year == 0 {
		result.Year = yearFromRaw(raw)
	}
	return result, nil
}

// genreValues collects every genre value in the file. Repeating frames are
// common (Vorbis comments and ID3v2 both allow it); the single string returned
// by the library is used as a fallback for formats that only expose one.
func genreValues(raw map[string]interface{}, fallback string) []string {
	var values []string
	for key, value := range raw {
		if normalizeKey(key) != "genre" && normalizeKey(key) != "tcon" {
			continue
		}
		values = append(values, stringValues(value)...)
	}
	if len(values) == 0 && clean(fallback) != "" && !strings.HasPrefix(fallback, "(") {
		// ID3v1-style numeric genres such as "(17)" carry no name; they are
		// dropped rather than reported as an opaque code.
		values = append(values, clean(fallback))
	}
	return values
}

// pairFromRaw reads a "number/total" position, filling in the total from a
// separate frame when the file stores it that way.
func pairFromRaw(raw map[string]interface{}, knownTotal int, numberKeys, totalKeys []string) (int, int) {
	number, total := intPairFromRaw(raw, numberKeys...)
	if total == 0 {
		if explicit, _ := intPairFromRaw(raw, totalKeys...); explicit != 0 {
			total = explicit
		} else {
			total = knownTotal
		}
	}
	return number, total
}

// intPairFromRaw looks up the first parseable position value among the keys,
// comparing key spellings after normalizeKey.
func intPairFromRaw(raw map[string]interface{}, keys ...string) (int, int) {
	wanted := make(map[string]struct{}, len(keys))
	for _, key := range keys {
		wanted[normalizeKey(key)] = struct{}{}
	}
	for key, value := range raw {
		if _, ok := wanted[normalizeKey(key)]; !ok {
			continue
		}
		for _, candidate := range stringValues(value) {
			if number, total := parsePair(candidate); number != 0 || total != 0 {
				return number, total
			}
		}
	}
	return 0, 0
}

// parsePair parses "3", "3/12", "3 of 12", or "3-12" into a number and total.
// Non-numeric words such as "of" are ignored, so tagger phrasing does not break
// album ordering.
func parsePair(value string) (int, int) {
	fields := strings.FieldsFunc(value, func(r rune) bool {
		return r == '/' || r == '\\' || r == '-' || r == ' '
	})
	numbers := make([]int, 0, 2)
	for _, field := range fields {
		if number, err := strconv.Atoi(field); err == nil {
			numbers = append(numbers, number)
		}
	}
	switch len(numbers) {
	case 0:
		return 0, 0
	case 1:
		return numbers[0], 0
	default:
		return numbers[0], numbers[1]
	}
}

// yearFromRaw looks for a date frame when the library could not derive a year,
// for example a "date" Vorbis comment that is not in a recognized form.
func yearFromRaw(raw map[string]interface{}) int {
	for key, value := range raw {
		switch normalizeKey(key) {
		case "date", "year", "tdrc", "tyer":
			for _, candidate := range stringValues(value) {
				if year := parseYear(candidate); year != 0 {
					return year
				}
			}
		}
	}
	return 0
}

// parseYear extracts a four-digit year from the leading part of a date value.
func parseYear(value string) int {
	value = clean(value)
	if len(value) < 4 {
		return 0
	}
	year, err := strconv.Atoi(value[:4])
	if err != nil || year < 1000 || year > 2999 {
		return 0
	}
	return year
}

// stringValues flattens the value shapes the tag library uses for repeated or
// raw frames.
func stringValues(value interface{}) []string {
	switch typed := value.(type) {
	case string:
		if cleaned := clean(typed); cleaned != "" {
			return []string{cleaned}
		}
	case []string:
		return cleanAll(typed)
	case []interface{}:
		values := make([]string, 0, len(typed))
		for _, item := range typed {
			values = append(values, stringValues(item)...)
		}
		return values
	case []byte:
		if cleaned := clean(string(typed)); cleaned != "" {
			return []string{cleaned}
		}
	}
	return nil
}

func cleanAll(values []string) []string {
	cleaned := make([]string, 0, len(values))
	for _, value := range values {
		if value = clean(value); value != "" {
			cleaned = append(cleaned, value)
		}
	}
	return cleaned
}

func clean(value string) string {
	return strings.TrimSpace(strings.Trim(strings.TrimSpace(value), "\x00"))
}

// normalizeKey folds the key spellings used by different tag formats, so that
// "MusicBrainz Album Id", "MUSICBRAINZ_ALBUMID", and "musicbrainz-albumid" all
// compare equal.
func normalizeKey(key string) string {
	key = strings.ToLower(key)
	replacer := strings.NewReplacer(" ", "", "_", "", "-", "")
	return replacer.Replace(key)
}
