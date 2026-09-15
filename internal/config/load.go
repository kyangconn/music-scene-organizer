package config

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

// SearchPaths returns the file locations checked, in order, when no explicit
// configuration file is given.
func SearchPaths() []string {
	paths := []string{"mso.yaml", "mso.yml"}
	switch {
	case os.Getenv("XDG_CONFIG_HOME") != "":
		paths = append(paths, filepath.Join(os.Getenv("XDG_CONFIG_HOME"), "mso", "config.yaml"))
	case os.Getenv("HOME") != "":
		paths = append(paths, filepath.Join(os.Getenv("HOME"), ".config", "mso", "config.yaml"))
	}
	return paths
}

// FindFile returns the first existing file among SearchPaths, or "" when none
// of them exists. An explicit --config path bypasses this search entirely.
func FindFile() (string, error) {
	for _, path := range SearchPaths() {
		info, err := os.Stat(path)
		switch {
		case err == nil && info.IsDir():
			return "", fmt.Errorf("configuration path %s is a directory", path)
		case err == nil:
			return path, nil
		case errors.Is(err, os.ErrNotExist):
			continue
		default:
			return "", fmt.Errorf("inspect configuration path %s: %w", path, err)
		}
	}
	return "", nil
}

// Load reads the configuration file at path on top of Default and returns the
// validated result. An empty path returns the defaults unchanged.
//
// Unknown keys are rejected: a mistyped switch must fail loudly instead of
// silently falling back to its default.
func Load(path string) (Config, error) {
	cfg := Default()
	if path == "" {
		return cfg, cfg.Validate()
	}

	data, err := os.ReadFile(path)
	if err != nil {
		return Config{}, fmt.Errorf("read configuration %s: %w", path, err)
	}

	var file fileConfig
	decoder := yaml.NewDecoder(bytes.NewReader(data))
	decoder.KnownFields(true)
	switch err := decoder.Decode(&file); {
	case errors.Is(err, io.EOF):
		// An empty file is a valid way to say "use the defaults".
	case err != nil:
		return Config{}, fmt.Errorf("parse configuration %s: %w", path, err)
	}
	if err := decoder.Decode(new(fileConfig)); !errors.Is(err, io.EOF) {
		return Config{}, fmt.Errorf("parse configuration %s: expected a single YAML document", path)
	}

	file.applyTo(&cfg)
	cfg.normalize()
	if err := cfg.Validate(); err != nil {
		return Config{}, fmt.Errorf("invalid configuration %s: %w", path, err)
	}
	return cfg, nil
}

// fileConfig mirrors the YAML document. Optional sections and tri-state values
// are pointers so "absent" stays distinguishable from "explicitly disabled";
// that keeps every default in Default().
type fileConfig struct {
	Roots    []fileRoot    `yaml:"roots"`
	State    *fileState    `yaml:"state"`
	Scan     *fileScan     `yaml:"scan"`
	Analyzer *fileAnalyzer `yaml:"analyzer"`
	Classify *fileClassify `yaml:"classify"`
	Review   *fileReview   `yaml:"review"`
	Export   *fileExport   `yaml:"export"`
	Sync     *fileSync     `yaml:"sync"`
}

type fileRoot struct {
	Path      string `yaml:"path"`
	Recursive *bool  `yaml:"recursive"`
}

type fileState struct {
	Enabled *bool   `yaml:"enabled"`
	Path    *string `yaml:"path"`
}

type fileScan struct {
	Extensions        []string `yaml:"extensions"`
	FollowSymlinks    *bool    `yaml:"follow_symlinks"`
	MinFileAgeSeconds *int     `yaml:"min_file_age_seconds"`
}

type fileAnalyzer struct {
	Enabled        *bool   `yaml:"enabled"`
	Mode           *string `yaml:"mode"`
	Endpoint       *string `yaml:"endpoint"`
	TimeoutSeconds *int    `yaml:"timeout_seconds"`
}

type fileClassify struct {
	Enabled       *bool    `yaml:"enabled"`
	AutoThreshold *float64 `yaml:"auto_threshold"`
	ReviewMargin  *float64 `yaml:"review_margin"`
}

type fileReview struct {
	Enabled *bool `yaml:"enabled"`
}

type fileExport struct {
	M3U8            *filePlaylist `yaml:"m3u8"`
	XSPF            *filePlaylist `yaml:"xspf"`
	PendingPlaylist *bool         `yaml:"pending_playlist"`
}

type filePlaylist struct {
	Enabled   *bool   `yaml:"enabled"`
	OutputDir *string `yaml:"output_dir"`
	PathMode  *string `yaml:"path_mode"`
}

type fileSync struct {
	Enabled  *bool   `yaml:"enabled"`
	Endpoint *string `yaml:"endpoint"`
}

func (f fileConfig) applyTo(cfg *Config) {
	if f.Roots != nil {
		cfg.Roots = make([]Root, 0, len(f.Roots))
		for _, root := range f.Roots {
			cfg.Roots = append(cfg.Roots, Root{
				Path:      root.Path,
				Recursive: boolOr(root.Recursive, true),
			})
		}
	}

	if section := f.State; section != nil {
		cfg.State.Enabled = boolOr(section.Enabled, cfg.State.Enabled)
		cfg.State.Path = stringOr(section.Path, cfg.State.Path)
	}

	if section := f.Scan; section != nil {
		if section.Extensions != nil {
			cfg.Scan.Extensions = section.Extensions
		}
		cfg.Scan.FollowSymlinks = boolOr(section.FollowSymlinks, cfg.Scan.FollowSymlinks)
		cfg.Scan.MinFileAgeSeconds = intOr(section.MinFileAgeSeconds, cfg.Scan.MinFileAgeSeconds)
	}

	if section := f.Analyzer; section != nil {
		cfg.Analyzer.Enabled = boolOr(section.Enabled, cfg.Analyzer.Enabled)
		cfg.Analyzer.Mode = stringOr(section.Mode, cfg.Analyzer.Mode)
		cfg.Analyzer.Endpoint = stringOr(section.Endpoint, cfg.Analyzer.Endpoint)
		cfg.Analyzer.TimeoutSeconds = intOr(section.TimeoutSeconds, cfg.Analyzer.TimeoutSeconds)
	}

	if section := f.Classify; section != nil {
		cfg.Classify.Enabled = boolOr(section.Enabled, cfg.Classify.Enabled)
		cfg.Classify.AutoThreshold = floatOr(section.AutoThreshold, cfg.Classify.AutoThreshold)
		cfg.Classify.ReviewMargin = floatOr(section.ReviewMargin, cfg.Classify.ReviewMargin)
	}

	if section := f.Review; section != nil {
		cfg.Review.Enabled = boolOr(section.Enabled, cfg.Review.Enabled)
	}

	if section := f.Export; section != nil {
		applyPlaylist(&cfg.Export.M3U8, section.M3U8)
		applyPlaylist(&cfg.Export.XSPF, section.XSPF)
		cfg.Export.PendingPlaylist = boolOr(section.PendingPlaylist, cfg.Export.PendingPlaylist)
	}

	if section := f.Sync; section != nil {
		cfg.Sync.Enabled = boolOr(section.Enabled, cfg.Sync.Enabled)
		cfg.Sync.Endpoint = stringOr(section.Endpoint, cfg.Sync.Endpoint)
	}
}

func applyPlaylist(target *Playlist, file *filePlaylist) {
	if file == nil {
		return
	}
	target.Enabled = boolOr(file.Enabled, target.Enabled)
	target.OutputDir = stringOr(file.OutputDir, target.OutputDir)
	target.PathMode = stringOr(file.PathMode, target.PathMode)
}

// normalize folds values that are case- or whitespace-insensitive into their
// canonical form. Anything that cannot be normalized is left for Validate to
// report rather than guessed at here.
func (c *Config) normalize() {
	for i := range c.Roots {
		// An empty path is left untouched so Validate can report it instead of
		// being silently folded into the current directory.
		if strings.TrimSpace(c.Roots[i].Path) == "" {
			continue
		}
		c.Roots[i].Path = normalizePath(c.Roots[i].Path)
	}
	for i, ext := range c.Scan.Extensions {
		ext = strings.ToLower(strings.TrimSpace(ext))
		if ext != "" && !strings.HasPrefix(ext, ".") {
			ext = "." + ext
		}
		c.Scan.Extensions[i] = ext
	}
	c.Analyzer.Mode = strings.ToLower(strings.TrimSpace(c.Analyzer.Mode))
	c.Analyzer.Endpoint = strings.TrimSpace(c.Analyzer.Endpoint)
	c.Export.M3U8.PathMode = strings.ToLower(strings.TrimSpace(c.Export.M3U8.PathMode))
	c.Export.XSPF.PathMode = strings.ToLower(strings.TrimSpace(c.Export.XSPF.PathMode))
	c.Sync.Endpoint = strings.TrimSpace(c.Sync.Endpoint)
}

func boolOr(value *bool, fallback bool) bool {
	if value == nil {
		return fallback
	}
	return *value
}

func stringOr(value *string, fallback string) string {
	if value == nil {
		return fallback
	}
	return *value
}

func intOr(value *int, fallback int) int {
	if value == nil {
		return fallback
	}
	return *value
}

func floatOr(value *float64, fallback float64) float64 {
	if value == nil {
		return fallback
	}
	return *value
}
