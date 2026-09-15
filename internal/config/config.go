// Package config defines the mso configuration surface.
//
// Every optional capability is a switch in this file. Defaults live only in
// Default(); a configuration file never has to restate them, and inner packages
// never invent their own fallbacks. Load returns a fully populated, validated
// snapshot that the rest of the program can treat as immutable.
package config

import (
	"fmt"
	"net/url"
	"path/filepath"
	"strings"
)

// Analyzer modes.
const (
	AnalyzerModeDisabled = "disabled"
	AnalyzerModeHTTP     = "http"
)

// Export path modes. They record how a playlist references its tracks; the
// source audio itself is never touched either way.
const (
	PathModeRelative = "relative"
	PathModeAbsolute = "absolute"
)

// Config is the validated runtime configuration.
type Config struct {
	Roots    []Root   `yaml:"roots"`
	State    State    `yaml:"state"`
	Scan     Scan     `yaml:"scan"`
	Analyzer Analyzer `yaml:"analyzer"`
	Classify Classify `yaml:"classify"`
	Review   Review   `yaml:"review"`
	Export   Export   `yaml:"export"`
	Sync     Sync     `yaml:"sync"`
}

// Root is one controlled scan directory. Roots are read-only: the tool never
// moves, rewrites, or deletes anything below them.
type Root struct {
	// Path is resolved against the process working directory when relative.
	Path string `yaml:"path"`

	// Recursive controls whether subdirectories are scanned. Defaults to true.
	Recursive bool `yaml:"recursive"`
}

// State configures the local embedded store used for incremental scans,
// classification results, human overrides, and error bookkeeping.
type State struct {
	Enabled bool   `yaml:"enabled"`
	Path    string `yaml:"path"`
}

// Scan configures file discovery.
type Scan struct {
	// Extensions are the accepted audio file extensions, lower-case and with a
	// leading dot.
	Extensions []string `yaml:"extensions"`

	// FollowSymlinks includes symlinked files and directories. Off by default
	// so a scan cannot escape its roots.
	FollowSymlinks bool `yaml:"follow_symlinks"`

	// MinFileAgeSeconds skips files modified more recently than this, so a
	// library that is still being copied is not scanned half-written. Zero
	// disables the wait.
	MinFileAgeSeconds int `yaml:"min_file_age_seconds"`
}

// Analyzer configures the optional DSP/model evidence source. It is a sidecar
// (or in-process plugin later); classification must keep working without it.
type Analyzer struct {
	Enabled        bool   `yaml:"enabled"`
	Mode           string `yaml:"mode"`
	Endpoint       string `yaml:"endpoint"`
	TimeoutSeconds int    `yaml:"timeout_seconds"`
}

// Classify configures the explainable scene preset rules.
type Classify struct {
	Enabled bool `yaml:"enabled"`

	// AutoThreshold is the minimum top score for an automatic decision.
	AutoThreshold float64 `yaml:"auto_threshold"`

	// ReviewMargin sends a track to review when the two best presets are
	// closer than this.
	ReviewMargin float64 `yaml:"review_margin"`
}

// Review configures the human confirmation workflow.
type Review struct {
	Enabled bool `yaml:"enabled"`
}

// Export configures playlist output. Each format has its own switch.
type Export struct {
	M3U8            Playlist `yaml:"m3u8"`
	XSPF            Playlist `yaml:"xspf"`
	PendingPlaylist bool     `yaml:"pending_playlist"`
}

// Playlist is one export target.
type Playlist struct {
	Enabled   bool   `yaml:"enabled"`
	OutputDir string `yaml:"output_dir"`
	PathMode  string `yaml:"path_mode"`
}

// Sync configures the optional Music Online instance link. Credentials are not
// part of this file; they are supplied out of band when the module lands.
type Sync struct {
	Enabled  bool   `yaml:"enabled"`
	Endpoint string `yaml:"endpoint"`
}

// Default returns the built-in configuration: every optional capability off,
// scanning limited to common audio extensions, and no source mutation of any
// kind enabled by default.
func Default() Config {
	return Config{
		Scan: Scan{
			Extensions: []string{
				".aac", ".aif", ".aiff", ".ape", ".dsf", ".flac", ".m4a",
				".mp3", ".oga", ".ogg", ".opus", ".wav", ".wma", ".wv",
			},
			FollowSymlinks:    false,
			MinFileAgeSeconds: 30,
		},
		State: State{
			Enabled: false,
			Path:    "mso-state.db",
		},
		Analyzer: Analyzer{
			Enabled:        false,
			Mode:           AnalyzerModeDisabled,
			TimeoutSeconds: 300,
		},
		Classify: Classify{
			Enabled:       false,
			AutoThreshold: 0.65,
			ReviewMargin:  0.12,
		},
		Export: Export{
			M3U8: Playlist{Enabled: false, OutputDir: "playlists", PathMode: PathModeRelative},
			XSPF: Playlist{Enabled: false, OutputDir: "playlists", PathMode: PathModeRelative},
		},
	}
}

// Validate reports whether the configuration is internally consistent and
// usable. It performs no filesystem or network access, so it stays cheap and
// reproducible; existence of the configured paths is checked by the commands
// that actually need them.
func (c Config) Validate() error {
	if err := validateRoots(c.Roots); err != nil {
		return err
	}
	if err := validateScan(c.Scan); err != nil {
		return err
	}
	if err := validateState(c.State); err != nil {
		return err
	}
	if err := validateAnalyzer(c.Analyzer); err != nil {
		return err
	}
	if err := validateClassify(c.Classify); err != nil {
		return err
	}
	if err := validateExport(c.Export); err != nil {
		return err
	}
	if err := validateSync(c.Sync); err != nil {
		return err
	}
	return nil
}

func validateRoots(roots []Root) error {
	seen := make(map[string]int, len(roots))
	for i, root := range roots {
		if strings.TrimSpace(root.Path) == "" {
			return fmt.Errorf("roots[%d]: path must not be empty", i)
		}
		cleaned := normalizePath(root.Path)
		if prev, ok := seen[cleaned]; ok {
			return fmt.Errorf("roots[%d] %q is already listed at roots[%d]", i, root.Path, prev)
		}
		seen[cleaned] = i
	}
	for i, root := range roots {
		for j, other := range roots {
			if i == j {
				continue
			}
			if within(root.Path, other.Path) {
				return fmt.Errorf(
					"roots[%d] %q is inside roots[%d] %q: overlapping roots would scan the same files twice",
					i, root.Path, j, other.Path,
				)
			}
		}
	}
	return nil
}

// within reports whether child is strictly below parent.
func within(child, parent string) bool {
	rel, err := filepath.Rel(normalizePath(parent), normalizePath(child))
	if err != nil {
		// Paths that cannot be compared (for example an absolute against a
		// relative path) are left to the commands that resolve them.
		return false
	}
	return rel != "." && rel != ".." &&
		!strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

// normalizePath cleans a configured path. Relative paths stay relative; they
// are resolved against the process working directory when they are used.
func normalizePath(path string) string {
	return filepath.Clean(strings.TrimSpace(path))
}

// validateEndpoint checks an optional HTTP(S) target: absolute, no embedded
// credentials, and no fragment.
func validateEndpoint(field, raw string) error {
	if strings.TrimSpace(raw) == "" {
		return fmt.Errorf("%s is required", field)
	}
	parsed, err := url.Parse(raw)
	if err != nil {
		return fmt.Errorf("%s: %w", field, err)
	}
	if parsed.Scheme != "http" && parsed.Scheme != "https" {
		return fmt.Errorf("%s must be an absolute http(s) URL, got %q", field, raw)
	}
	if parsed.Host == "" {
		return fmt.Errorf("%s must include a host, got %q", field, raw)
	}
	if parsed.User != nil {
		return fmt.Errorf("%s must not embed credentials", field)
	}
	if parsed.Fragment != "" {
		return fmt.Errorf("%s must not include a fragment", field)
	}
	return nil
}

func validateScan(scan Scan) error {
	if len(scan.Extensions) == 0 {
		return fmt.Errorf("scan.extensions must not be empty")
	}
	seen := make(map[string]int, len(scan.Extensions))
	for i, ext := range scan.Extensions {
		switch {
		case ext == "":
			return fmt.Errorf("scan.extensions[%d]: must not be empty", i)
		case !strings.HasPrefix(ext, "."):
			return fmt.Errorf("scan.extensions[%d]: %q must start with a dot", i, ext)
		case strings.ContainsAny(ext, `/\`):
			return fmt.Errorf("scan.extensions[%d]: %q must not contain a path separator", i, ext)
		}
		if prev, ok := seen[ext]; ok {
			return fmt.Errorf("scan.extensions[%d]: %q is already listed at scan.extensions[%d]", i, ext, prev)
		}
		seen[ext] = i
	}
	if scan.MinFileAgeSeconds < 0 {
		return fmt.Errorf("scan.min_file_age_seconds must not be negative, got %d", scan.MinFileAgeSeconds)
	}
	return nil
}

func validateState(state State) error {
	if state.Enabled && strings.TrimSpace(state.Path) == "" {
		return fmt.Errorf("state.path is required when state.enabled is true")
	}
	return nil
}

func validateAnalyzer(analyzer Analyzer) error {
	switch analyzer.Mode {
	case AnalyzerModeDisabled, AnalyzerModeHTTP:
	default:
		return fmt.Errorf(
			"analyzer.mode must be %q or %q, got %q",
			AnalyzerModeDisabled, AnalyzerModeHTTP, analyzer.Mode,
		)
	}
	if analyzer.Enabled && analyzer.Mode != AnalyzerModeHTTP {
		return fmt.Errorf("analyzer.enabled requires analyzer.mode %q", AnalyzerModeHTTP)
	}
	if analyzer.Mode == AnalyzerModeHTTP || analyzer.Enabled {
		if err := validateEndpoint("analyzer.endpoint", analyzer.Endpoint); err != nil {
			return err
		}
	}
	if analyzer.TimeoutSeconds < 1 || analyzer.TimeoutSeconds > 3600 {
		return fmt.Errorf("analyzer.timeout_seconds must be in 1..3600, got %d", analyzer.TimeoutSeconds)
	}
	return nil
}

func validateClassify(classify Classify) error {
	if classify.AutoThreshold <= 0 || classify.AutoThreshold > 1 {
		return fmt.Errorf("classify.auto_threshold must be in (0, 1], got %v", classify.AutoThreshold)
	}
	if classify.ReviewMargin < 0 || classify.ReviewMargin > 1 {
		return fmt.Errorf("classify.review_margin must be in [0, 1], got %v", classify.ReviewMargin)
	}
	return nil
}

func validateExport(export Export) error {
	targets := map[string]Playlist{"export.m3u8": export.M3U8, "export.xspf": export.XSPF}
	for name, target := range targets {
		if !target.Enabled {
			continue
		}
		if strings.TrimSpace(target.OutputDir) == "" {
			return fmt.Errorf("%s.output_dir is required when it is enabled", name)
		}
		switch target.PathMode {
		case PathModeRelative, PathModeAbsolute:
		default:
			return fmt.Errorf(
				"%s.path_mode must be %q or %q, got %q",
				name, PathModeRelative, PathModeAbsolute, target.PathMode,
			)
		}
	}
	return nil
}

func validateSync(sync Sync) error {
	if !sync.Enabled {
		return nil
	}
	return validateEndpoint("sync.endpoint", sync.Endpoint)
}
