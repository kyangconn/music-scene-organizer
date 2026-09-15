package cli

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/kyangconn/music-scene-organizer/internal/config"
	"github.com/kyangconn/music-scene-organizer/internal/scan"
)

// runScan walks the configured roots and reports what it found. It only reads:
// no state is written and no playlist is produced yet.
func runScan(args []string, stdout, stderr io.Writer) error {
	flags := flag.NewFlagSet(ProgramName+" scan", flag.ContinueOnError)
	flags.SetOutput(stderr)
	path := flags.String("config", "", "path to the configuration file (default: search mso.yaml and XDG paths)")
	asJSON := flags.Bool("json", false, "print the full result as JSON")
	list := flags.Bool("list", false, "list every discovered track")
	if err := flags.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if flags.NArg() > 0 {
		return fmt.Errorf("scan: unexpected argument %q", flags.Arg(0))
	}

	source, err := resolveConfigPath(*path)
	if err != nil {
		return err
	}
	cfg, err := config.Load(source)
	if err != nil {
		return err
	}

	roots := scanRoots(cfg)
	if len(roots) == 0 {
		return fmt.Errorf("no scan roots configured: add roots to %s", configHint(source))
	}
	if err := scan.ValidateRoots(roots); err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	result, err := scan.Run(ctx, scan.Options{
		Roots:          roots,
		Extensions:     cfg.Scan.Extensions,
		FollowSymlinks: cfg.Scan.FollowSymlinks,
		MinFileAge:     time.Duration(cfg.Scan.MinFileAgeSeconds) * time.Second,
	})
	switch {
	case errors.Is(err, context.Canceled):
		return errors.New("scan cancelled")
	case err != nil:
		return err
	}

	if *asJSON {
		return writeScanJSON(stdout, roots, result)
	}
	writeScanReport(stdout, roots, result, cfg.Scan.MinFileAgeSeconds, *list)
	return nil
}

// scanRoots converts the configured roots into scanner input.
func scanRoots(cfg config.Config) []scan.Root {
	roots := make([]scan.Root, 0, len(cfg.Roots))
	for _, root := range cfg.Roots {
		roots = append(roots, scan.Root{Path: root.Path, Recursive: root.Recursive})
	}
	return roots
}

func configHint(source string) string {
	if source == "" {
		return "mso.yaml"
	}
	return source
}

// rootSummary aggregates one root's contribution to a result.
type rootSummary struct {
	root   scan.Root
	tracks int
	bytes  int64
}

func summarize(roots []scan.Root, result scan.Result) []rootSummary {
	summaries := make([]rootSummary, 0, len(roots))
	index := make(map[string]int, len(roots))
	for _, root := range roots {
		index[root.Path] = len(summaries)
		summaries = append(summaries, rootSummary{root: root})
	}
	for _, track := range result.Tracks {
		position, ok := index[track.Root]
		if !ok {
			continue
		}
		summaries[position].tracks++
		summaries[position].bytes += track.Size
	}
	return summaries
}

func writeScanReport(w io.Writer, roots []scan.Root, result scan.Result, minFileAgeSeconds int, list bool) {
	summaries := summarize(roots, result)

	var totalTracks int
	var totalBytes int64
	for _, summary := range summaries {
		totalTracks += summary.tracks
		totalBytes += summary.bytes
	}

	fmt.Fprintf(w, "Scanned %s\n", plural(len(roots), "root", "roots"))
	for _, summary := range summaries {
		fmt.Fprintf(w, "  %-40s %s %12s\n",
			fmt.Sprintf("%s (%s)", summary.root.Path, recursionLabel(summary.root.Recursive)),
			countLabel(summary.tracks, "track", "tracks"), humanBytes(summary.bytes),
		)
	}
	fmt.Fprintf(w, "  %-40s %s %12s\n", "total",
		countLabel(totalTracks, "track", "tracks"), humanBytes(totalBytes))
	fmt.Fprintf(w, "  %-40s %s\n", skippedLabel(minFileAgeSeconds),
		countLabel(result.SkippedTooRecent, "file", "files"))
	fmt.Fprintf(w, "  %-40s %6d\n", "issues", len(result.Issues))

	if list {
		fmt.Fprintln(w)
		for _, track := range result.Tracks {
			fmt.Fprintln(w, "  "+track.Path)
		}
	}
	if len(result.Issues) > 0 {
		fmt.Fprintln(w)
		fmt.Fprintln(w, "Issues")
		for _, issue := range result.Issues {
			fmt.Fprintf(w, "  %s: %v\n", issue.Path, issue.Err)
		}
	}
}

func skippedLabel(minFileAgeSeconds int) string {
	if minFileAgeSeconds <= 0 {
		return "skipped (age filter off)"
	}
	return fmt.Sprintf("skipped (newer than %ds)", minFileAgeSeconds)
}

// plural renders "1 root" / "2 roots".
func plural(count int, singular, pluralForm string) string {
	if count == 1 {
		return fmt.Sprintf("%d %s", count, singular)
	}
	return fmt.Sprintf("%d %s", count, pluralForm)
}

// countLabel renders a right-aligned "     1 track" / "     3 tracks".
func countLabel(count int, singular, pluralForm string) string {
	if count == 1 {
		return fmt.Sprintf("%6d %s", count, singular)
	}
	return fmt.Sprintf("%6d %s", count, pluralForm)
}

// humanBytes renders a byte count with a binary unit.
func humanBytes(size int64) string {
	const unit = 1024
	if size < unit {
		return fmt.Sprintf("%d B", size)
	}
	value := float64(size)
	for _, suffix := range []string{"KiB", "MiB", "GiB", "TiB", "PiB"} {
		value /= unit
		if value < unit {
			return fmt.Sprintf("%.1f %s", value, suffix)
		}
	}
	return fmt.Sprintf("%.1f EiB", value/unit)
}

// JSON report shapes. They are deliberately separate from the scan package
// types: the wire format is a user-facing contract, while scan.Track stays a
// domain value that is free to change.
type jsonReport struct {
	Roots   []jsonRoot  `json:"roots"`
	Tracks  []jsonTrack `json:"tracks"`
	Issues  []jsonIssue `json:"issues"`
	Summary jsonSummary `json:"summary"`
}

type jsonRoot struct {
	Path      string `json:"path"`
	Recursive bool   `json:"recursive"`
	Tracks    int    `json:"tracks"`
	Bytes     int64  `json:"bytes"`
}

type jsonTrack struct {
	Path       string `json:"path"`
	Root       string `json:"root"`
	Size       int64  `json:"size"`
	ModifiedAt string `json:"modified_at"`
}

type jsonIssue struct {
	Path  string `json:"path"`
	Error string `json:"error"`
}

type jsonSummary struct {
	Tracks           int   `json:"tracks"`
	Bytes            int64 `json:"bytes"`
	SkippedTooRecent int   `json:"skipped_too_recent"`
	Issues           int   `json:"issues"`
}

func writeScanJSON(w io.Writer, roots []scan.Root, result scan.Result) error {
	report := jsonReport{
		Roots:  make([]jsonRoot, 0, len(roots)),
		Tracks: make([]jsonTrack, 0, len(result.Tracks)),
		Issues: make([]jsonIssue, 0, len(result.Issues)),
	}
	for _, summary := range summarize(roots, result) {
		report.Roots = append(report.Roots, jsonRoot{
			Path:      summary.root.Path,
			Recursive: summary.root.Recursive,
			Tracks:    summary.tracks,
			Bytes:     summary.bytes,
		})
		report.Summary.Tracks += summary.tracks
		report.Summary.Bytes += summary.bytes
	}
	for _, track := range result.Tracks {
		report.Tracks = append(report.Tracks, jsonTrack{
			Path:       track.Path,
			Root:       track.Root,
			Size:       track.Size,
			ModifiedAt: track.ModTime.Format(time.RFC3339),
		})
	}
	for _, issue := range result.Issues {
		report.Issues = append(report.Issues, jsonIssue{Path: issue.Path, Error: issue.Err.Error()})
	}
	report.Summary.SkippedTooRecent = result.SkippedTooRecent
	report.Summary.Issues = len(result.Issues)

	encoder := json.NewEncoder(w)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(report); err != nil {
		return fmt.Errorf("encode scan report: %w", err)
	}
	return nil
}
