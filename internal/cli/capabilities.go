package cli

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/kyangconn/music-scene-organizer/internal/config"
)

// capability is one switchable feature: the command that exposes it, the
// configuration switch that turns it on, and whether this build implements it.
//
// Declaring a capability before implementing it keeps the switch surface
// honest: the switch exists, the CLI accepts the command, and both say plainly
// that the behavior is not there yet instead of quietly doing nothing.
type capability struct {
	// command is the CLI command name, empty when the capability has no
	// command of its own (it only has a switch).
	command string

	// label is the name shown in the capability table.
	label string

	// usage is the one-line description shown in help.
	usage string

	// switches names the configuration keys that turn the capability on.
	switches string

	// implemented reports whether this build can actually do the work.
	implemented bool

	// enabled reads the capability's switch state from a loaded configuration.
	enabled func(config.Config) bool

	// run executes an implemented command.
	run func(args []string, stdout, stderr io.Writer) error
}

// capabilities returns every switchable capability in display order. A command
// appears in help as soon as it is declared, marked as unimplemented until its
// module lands.
func capabilities() []capability {
	caps := []capability{
		{
			command: "analyze", label: "analyze",
			usage:    "Derive audio features from the optional analyzer sidecar",
			switches: "analyzer.enabled",
			enabled:  func(cfg config.Config) bool { return cfg.Analyzer.Enabled },
		},
		{
			command: "classify", label: "classify",
			usage:    "Assign the four scene presets from the collected evidence",
			switches: "classify.enabled",
			enabled:  func(cfg config.Config) bool { return cfg.Classify.Enabled },
		},
		{
			command: "export", label: "export",
			usage:    "Write M3U8/XSPF playlists",
			switches: "export.m3u8.enabled, export.xspf.enabled, export.pending_playlist",
			enabled: func(cfg config.Config) bool {
				return cfg.Export.M3U8.Enabled || cfg.Export.XSPF.Enabled || cfg.Export.PendingPlaylist
			},
		},
		{
			command: "review", label: "review",
			usage:    "Confirm or correct low-confidence tracks",
			switches: "review.enabled",
			enabled:  func(cfg config.Config) bool { return cfg.Review.Enabled },
		},
		{
			command: "scan", label: "scan",
			usage:       "List audio files under the configured roots (read-only)",
			switches:    "roots",
			implemented: true,
			enabled:     func(cfg config.Config) bool { return len(cfg.Roots) > 0 },
			run:         runScan,
		},
		{
			command: "stats", label: "stats",
			usage:       "Summarise tag coverage and the genre, artist, and year spread",
			switches:    "roots",
			implemented: true,
			enabled:     func(cfg config.Config) bool { return len(cfg.Roots) > 0 },
			run:         runStats,
		},
		{
			label:    "state",
			usage:    "Local embedded store for scan results, classifications, and overrides",
			switches: "state.enabled",
			enabled:  func(cfg config.Config) bool { return cfg.State.Enabled },
		},
		{
			command: "sync", label: "sync",
			usage:    "Push results to a Music Online instance (optional target)",
			switches: "sync.enabled",
			enabled:  func(cfg config.Config) bool { return cfg.Sync.Enabled },
		},
	}

	for i := range caps {
		if caps[i].command != "" && !caps[i].implemented {
			caps[i].run = gatedRunner(caps[i])
		}
	}
	return caps
}

// gatedRunner builds the command for a capability that is declared but not
// implemented. It loads the configuration so it can report the switch state,
// then fails with an explicit message either way.
func gatedRunner(cap capability) func(args []string, stdout, stderr io.Writer) error {
	return func(args []string, stdout, stderr io.Writer) error {
		flags := flag.NewFlagSet(ProgramName+" "+cap.command, flag.ContinueOnError)
		flags.SetOutput(stderr)
		path := flags.String("config", "", configFlagUsage)
		if err := flags.Parse(args); err != nil {
			if errors.Is(err, flag.ErrHelp) {
				return nil
			}
			return err
		}
		if flags.NArg() > 0 {
			return fmt.Errorf("%s: unexpected argument %q", cap.command, flags.Arg(0))
		}

		source, err := resolveConfigPath(*path)
		if err != nil {
			return err
		}
		cfg, err := config.Load(source)
		if err != nil {
			return err
		}

		if !cap.enabled(cfg) {
			return fmt.Errorf(
				"%s is turned off in %s: enable it with one of %s (the feature itself is not implemented yet)",
				cap.command, configHint(source), cap.switches,
			)
		}
		return fmt.Errorf(
			"%s is enabled in %s but not implemented yet; its configuration switch is already wired up",
			cap.command, configHint(source),
		)
	}
}

const configFlagUsage = "path to the configuration file (default: search mso.yaml and XDG paths)"
