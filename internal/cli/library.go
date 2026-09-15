package cli

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/kyangconn/music-scene-organizer/internal/config"
	"github.com/kyangconn/music-scene-organizer/internal/scan"
)

// interruptContext returns a context that is cancelled by Ctrl-C or SIGTERM, so
// long walks over network storage stop promptly.
func interruptContext() (context.Context, func()) {
	return signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
}

// scanConfiguredRoots performs the read-only walk that the commands which look
// at the library share. Configuration problems (no roots, unusable roots) fail
// before any walking starts; problems inside the tree are reported as issues in
// the result.
func scanConfiguredRoots(ctx context.Context, cfg config.Config, source string) ([]scan.Root, scan.Result, error) {
	roots := scanRoots(cfg)
	if len(roots) == 0 {
		return nil, scan.Result{}, fmt.Errorf("no scan roots configured: add roots to %s", configHint(source))
	}
	if err := scan.ValidateRoots(roots); err != nil {
		return nil, scan.Result{}, err
	}

	result, err := scan.Run(ctx, scan.Options{
		Roots:          roots,
		Extensions:     cfg.Scan.Extensions,
		FollowSymlinks: cfg.Scan.FollowSymlinks,
		MinFileAge:     time.Duration(cfg.Scan.MinFileAgeSeconds) * time.Second,
	})
	switch {
	case errors.Is(err, context.Canceled):
		return nil, scan.Result{}, errors.New("scan cancelled")
	case err != nil:
		return nil, scan.Result{}, err
	}
	return roots, result, nil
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

// loadConfig resolves the --config flag (or the default search) and loads the
// validated configuration.
func loadConfig(flagValue string) (config.Config, string, error) {
	source, err := resolveConfigPath(flagValue)
	if err != nil {
		return config.Config{}, "", err
	}
	cfg, err := config.Load(source)
	if err != nil {
		return config.Config{}, "", err
	}
	return cfg, source, nil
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

func emptyAsNone(value string) string {
	if value == "" {
		return "(unset)"
	}
	return value
}
