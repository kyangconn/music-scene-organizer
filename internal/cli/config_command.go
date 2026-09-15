package cli

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"strings"

	"github.com/kyangconn/music-scene-organizer/internal/config"
)

// runConfig prints the effective configuration: the values actually in force
// after defaults, the configuration file, and the switch state of every
// optional capability.
func runConfig(args []string, stdout, stderr io.Writer) error {
	flags := flag.NewFlagSet(ProgramName+" config", flag.ContinueOnError)
	flags.SetOutput(stderr)
	path := flags.String("config", "", configFlagUsage)
	if err := flags.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if flags.NArg() > 0 {
		return fmt.Errorf("config: unexpected argument %q", flags.Arg(0))
	}

	source, err := resolveConfigPath(*path)
	if err != nil {
		return err
	}
	cfg, err := config.Load(source)
	if err != nil {
		return err
	}

	printConfig(stdout, cfg, source)
	return nil
}

// resolveConfigPath turns the --config flag into a concrete path to load. It
// returns "" when no file was named and the default search found none, which
// Load treats as "built-in defaults only".
func resolveConfigPath(flagValue string) (string, error) {
	if flagValue != "" {
		return flagValue, nil
	}
	return config.FindFile()
}

func printConfig(w io.Writer, cfg config.Config, source string) {
	label := source
	if label == "" {
		label = "(none found; built-in defaults in effect)"
	}
	fmt.Fprintln(w, "Configuration")
	writeField(w, "file", label)

	if len(cfg.Roots) == 0 {
		writeField(w, "roots", "none configured")
	} else {
		writeField(w, "roots", fmt.Sprintf("%d", len(cfg.Roots)))
		for _, root := range cfg.Roots {
			fmt.Fprintf(w, "  %-14s %s (%s)\n", "", root.Path, recursionLabel(root.Recursive))
		}
	}

	writeField(w, "state", fmt.Sprintf("%s  path=%s", enabledLabel(cfg.State.Enabled), cfg.State.Path))
	writeField(w, "scan", fmt.Sprintf(
		"extensions(%d)=%s  follow_symlinks=%t  min_file_age=%ds",
		len(cfg.Scan.Extensions), strings.Join(cfg.Scan.Extensions, ","),
		cfg.Scan.FollowSymlinks, cfg.Scan.MinFileAgeSeconds,
	))
	writeField(w, "analyzer", fmt.Sprintf(
		"%s  mode=%s  endpoint=%s  timeout=%ds",
		enabledLabel(cfg.Analyzer.Enabled), cfg.Analyzer.Mode,
		emptyAsNone(cfg.Analyzer.Endpoint), cfg.Analyzer.TimeoutSeconds,
	))
	writeField(w, "classify", fmt.Sprintf(
		"%s  auto_threshold=%g  review_margin=%g",
		enabledLabel(cfg.Classify.Enabled), cfg.Classify.AutoThreshold, cfg.Classify.ReviewMargin,
	))
	writeField(w, "review", enabledLabel(cfg.Review.Enabled))
	writeField(w, "export", fmt.Sprintf(
		"m3u8=%s  xspf=%s  pending_playlist=%s",
		playlistLabel(cfg.Export.M3U8), playlistLabel(cfg.Export.XSPF),
		enabledLabel(cfg.Export.PendingPlaylist),
	))
	writeField(w, "sync", fmt.Sprintf(
		"%s  endpoint=%s", enabledLabel(cfg.Sync.Enabled), emptyAsNone(cfg.Sync.Endpoint),
	))

	fmt.Fprintln(w)
	fmt.Fprintln(w, "Capabilities")
	for _, capability := range capabilities() {
		status := "implemented"
		if !capability.implemented {
			status = "not implemented yet"
		}
		fmt.Fprintf(w, "  %-10s %-9s %-19s switch: %s\n",
			capability.label, enabledLabel(capability.enabled(cfg)), status, capability.switches)
	}
}

// writeField prints one aligned "key  value" line.
func writeField(w io.Writer, key, value string) {
	fmt.Fprintf(w, "  %-14s %s\n", key, value)
}

func enabledLabel(enabled bool) string {
	if enabled {
		return "enabled"
	}
	return "disabled"
}

func recursionLabel(recursive bool) string {
	if recursive {
		return "recursive"
	}
	return "top level only"
}

func playlistLabel(playlist config.Playlist) string {
	if !playlist.Enabled {
		return "disabled"
	}
	return fmt.Sprintf("enabled (dir=%s, path_mode=%s)", playlist.OutputDir, playlist.PathMode)
}

func emptyAsNone(value string) string {
	if value == "" {
		return "(unset)"
	}
	return value
}
