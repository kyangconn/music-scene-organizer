package cli

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/kyangconn/music-scene-organizer/internal/stats"
)

// runStats summarises what the library actually contains: tag coverage and the
// genre, artist, and year distributions. It reads tags only; nothing is written.
func runStats(args []string, stdout, stderr io.Writer) error {
	flags := flag.NewFlagSet(ProgramName+" stats", flag.ContinueOnError)
	flags.SetOutput(stderr)
	path := flags.String("config", "", configFlagUsage)
	asJSON := flags.Bool("json", false, "print the full report as JSON")
	top := flags.Int("top", 25, "how many entries to show per distribution (0 for all)")
	if err := flags.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if flags.NArg() > 0 {
		return fmt.Errorf("stats: unexpected argument %q", flags.Arg(0))
	}
	if *top < 0 {
		return fmt.Errorf("stats: --top must not be negative, got %d", *top)
	}

	cfg, source, err := loadConfig(*path)
	if err != nil {
		return err
	}

	ctx, stop := interruptContext()
	defer stop()

	_, result, err := scanConfiguredRoots(ctx, cfg, source)
	if err != nil {
		return err
	}

	paths := make([]string, 0, len(result.Tracks))
	for _, track := range result.Tracks {
		paths = append(paths, track.Path)
	}

	report, err := stats.Collect(ctx, stats.Options{Paths: paths, Top: *top})
	if err != nil {
		return err
	}

	if *asJSON {
		return writeStatsJSON(stdout, report)
	}
	writeStatsReport(stdout, report, *top)
	return nil
}

func writeStatsReport(w io.Writer, report stats.Report, top int) {
	fmt.Fprintln(w, "Library statistics")
	writeField(w, "tracks", fmt.Sprintf("%d", report.Tracks))
	writeCount(w, "tags read", report.Tagged, report.Tracks)
	writeField(w, "no embedded tags", fmt.Sprintf("%d", report.NoTags))
	writeField(w, "unreadable", fmt.Sprintf("%d", report.Unreadable))
	writeCount(w, "with genre", report.WithGenre, report.Tracks)
	writeCount(w, "with artist", report.WithArtist, report.Tracks)
	writeCount(w, "with album", report.WithAlbum, report.Tracks)
	writeCount(w, "with year", report.WithYear, report.Tracks)
	writeField(w, "distinct genres", fmt.Sprintf("%d", len(report.Genres)))
	writeField(w, "distinct artists", fmt.Sprintf("%d", report.DistinctArtists))
	writeField(w, "distinct albums", fmt.Sprintf("%d", report.DistinctAlbums))

	writeDistribution(w, "Top genres", report.Genres, top)
	writeDistribution(w, "Top artists", report.Artists, top)
	writeDistribution(w, "Years", report.Years, top)

	if len(report.Issues) == 0 {
		return
	}
	fmt.Fprintln(w)
	fmt.Fprintln(w, "Issues")
	for _, issue := range report.Issues {
		fmt.Fprintf(w, "  %s: %v\n", issue.Path, issue.Err)
	}
}

// writeCount prints a count with its share of the total, for example
// "591  (43%)".
func writeCount(w io.Writer, label string, count, total int) {
	value := fmt.Sprintf("%d", count)
	if total > 0 {
		value = fmt.Sprintf("%d  (%d%%)", count, count*100/total)
	}
	writeField(w, label, value)
}

// writeDistribution prints one ranked list. Values are printed with quotes
// because real tags contain leading and trailing oddities.
func writeDistribution(w io.Writer, title string, entries []stats.ValueCount, top int) {
	if len(entries) == 0 {
		return
	}
	heading := title
	if top > 0 && len(entries) >= top {
		heading = fmt.Sprintf("%s (showing %d of at least %d)", title, len(entries), len(entries))
	}
	fmt.Fprintln(w)
	fmt.Fprintln(w, heading)
	for _, entry := range entries {
		fmt.Fprintf(w, "  %6d  %s\n", entry.Count, entry.Value)
	}
}

// JSON report shapes, kept separate from the stats package types so the wire
// format is a deliberate contract.
type statsJSON struct {
	Tracks          int                `json:"tracks"`
	Tagged          int                `json:"tagged"`
	NoTags          int                `json:"no_tags"`
	Unreadable      int                `json:"unreadable"`
	WithGenre       int                `json:"with_genre"`
	WithArtist      int                `json:"with_artist"`
	WithAlbum       int                `json:"with_album"`
	WithYear        int                `json:"with_year"`
	DistinctGenres  int                `json:"distinct_genres"`
	DistinctArtists int                `json:"distinct_artists"`
	DistinctAlbums  int                `json:"distinct_albums"`
	Genres          []stats.ValueCount `json:"genres"`
	Artists         []stats.ValueCount `json:"artists"`
	Years           []stats.ValueCount `json:"years"`
	Issues          []statsJSONIssue   `json:"issues"`
}

type statsJSONIssue struct {
	Path  string `json:"path"`
	Error string `json:"error"`
}

func writeStatsJSON(w io.Writer, report stats.Report) error {
	payload := statsJSON{
		Tracks:          report.Tracks,
		Tagged:          report.Tagged,
		NoTags:          report.NoTags,
		Unreadable:      report.Unreadable,
		WithGenre:       report.WithGenre,
		WithArtist:      report.WithArtist,
		WithAlbum:       report.WithAlbum,
		WithYear:        report.WithYear,
		DistinctGenres:  len(report.Genres),
		DistinctArtists: report.DistinctArtists,
		DistinctAlbums:  report.DistinctAlbums,
		Genres:          report.Genres,
		Artists:         report.Artists,
		Years:           report.Years,
		Issues:          make([]statsJSONIssue, 0, len(report.Issues)),
	}
	if payload.Genres == nil {
		payload.Genres = []stats.ValueCount{}
	}
	if payload.Artists == nil {
		payload.Artists = []stats.ValueCount{}
	}
	if payload.Years == nil {
		payload.Years = []stats.ValueCount{}
	}
	for _, issue := range report.Issues {
		payload.Issues = append(payload.Issues, statsJSONIssue{Path: issue.Path, Error: issue.Err.Error()})
	}

	encoder := json.NewEncoder(w)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(payload); err != nil {
		return fmt.Errorf("encode statistics: %w", err)
	}
	return nil
}
