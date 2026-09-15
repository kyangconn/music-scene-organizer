package config

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDefaultIsValid(t *testing.T) {
	cfg := Default()
	if err := cfg.Validate(); err != nil {
		t.Fatalf("Default().Validate() = %v, want nil", err)
	}
}

func TestDefaultKeepsOptionalCapabilitiesOff(t *testing.T) {
	cfg := Default()
	if cfg.State.Enabled || cfg.Analyzer.Enabled || cfg.Classify.Enabled ||
		cfg.Review.Enabled || cfg.Export.M3U8.Enabled || cfg.Export.XSPF.Enabled ||
		cfg.Export.PendingPlaylist || cfg.Sync.Enabled {
		t.Errorf("Default() enables an optional capability: %+v", cfg)
	}
}

func TestLoadEmptyPathReturnsDefaults(t *testing.T) {
	cfg, err := Load("")
	if err != nil {
		t.Fatalf("Load(\"\") = %v, want nil", err)
	}
	if len(cfg.Roots) != 0 {
		t.Errorf("Roots = %v, want none", cfg.Roots)
	}
	if cfg.Scan.MinFileAgeSeconds != Default().Scan.MinFileAgeSeconds {
		t.Errorf("MinFileAgeSeconds = %d, want the default", cfg.Scan.MinFileAgeSeconds)
	}
}

func TestLoadEmptyFileReturnsDefaults(t *testing.T) {
	path := writeConfig(t, "# nothing configured yet\n")

	cfg, err := Load(path)
	if err != nil {
		t.Fatalf("Load() = %v, want nil", err)
	}
	if cfg.Analyzer.Mode != AnalyzerModeDisabled {
		t.Errorf("Analyzer.Mode = %q, want %q", cfg.Analyzer.Mode, AnalyzerModeDisabled)
	}
}

func TestLoadAppliesOverridesOnTopOfDefaults(t *testing.T) {
	path := writeConfig(t, `
roots:
  - path: /srv/music
  - path: /srv/live
    recursive: false
scan:
  min_file_age_seconds: 0
export:
  m3u8:
    enabled: true
    output_dir: out/playlists
    path_mode: absolute
`)

	cfg, err := Load(path)
	if err != nil {
		t.Fatalf("Load() = %v, want nil", err)
	}

	if len(cfg.Roots) != 2 {
		t.Fatalf("len(Roots) = %d, want 2", len(cfg.Roots))
	}
	if !cfg.Roots[0].Recursive {
		t.Error("Roots[0].Recursive = false, want the default true")
	}
	if cfg.Roots[1].Recursive {
		t.Error("Roots[1].Recursive = true, want the explicit false")
	}
	if cfg.Scan.MinFileAgeSeconds != 0 {
		t.Errorf("MinFileAgeSeconds = %d, want the explicit 0", cfg.Scan.MinFileAgeSeconds)
	}
	if got := cfg.Scan.FollowSymlinks; got {
		t.Errorf("FollowSymlinks = %t, want the untouched default false", got)
	}
	if !cfg.Export.M3U8.Enabled {
		t.Error("Export.M3U8.Enabled = false, want the explicit true")
	}
	if cfg.Export.M3U8.OutputDir != "out/playlists" {
		t.Errorf("Export.M3U8.OutputDir = %q, want out/playlists", cfg.Export.M3U8.OutputDir)
	}
	if cfg.Export.M3U8.PathMode != PathModeAbsolute {
		t.Errorf("Export.M3U8.PathMode = %q, want %q", cfg.Export.M3U8.PathMode, PathModeAbsolute)
	}
	if cfg.Export.XSPF.Enabled {
		t.Error("Export.XSPF.Enabled = true, want the untouched default false")
	}
}

func TestLoadNormalizesValues(t *testing.T) {
	path := writeConfig(t, `
roots:
  - path: "  /srv/music/  "
scan:
  extensions: [" MP3 ", "flac", ".OGG"]
analyzer:
  mode: HTTP
  endpoint: "  http://127.0.0.1:8090/analyze  "
`)

	cfg, err := Load(path)
	if err != nil {
		t.Fatalf("Load() = %v, want nil", err)
	}

	if cfg.Roots[0].Path != "/srv/music" {
		t.Errorf("Roots[0].Path = %q, want /srv/music", cfg.Roots[0].Path)
	}
	want := []string{".mp3", ".flac", ".ogg"}
	for i, ext := range want {
		if cfg.Scan.Extensions[i] != ext {
			t.Errorf("Extensions[%d] = %q, want %q", i, cfg.Scan.Extensions[i], ext)
		}
	}
	if cfg.Analyzer.Mode != AnalyzerModeHTTP {
		t.Errorf("Analyzer.Mode = %q, want %q", cfg.Analyzer.Mode, AnalyzerModeHTTP)
	}
	if cfg.Analyzer.Endpoint != "http://127.0.0.1:8090/analyze" {
		t.Errorf("Analyzer.Endpoint = %q, want it trimmed", cfg.Analyzer.Endpoint)
	}
}

func TestLoadRejectsUnknownKeys(t *testing.T) {
	path := writeConfig(t, "export:\n  m3u:\n    enabled: true\n")

	_, err := Load(path)
	if err == nil {
		t.Fatal("Load() = nil, want an error for the unknown key")
	}
	if !strings.Contains(err.Error(), "m3u") {
		t.Errorf("error = %q, want it to name the unknown key", err)
	}
}

func TestLoadRejectsInvalidConfiguration(t *testing.T) {
	tests := []struct {
		name    string
		body    string
		wantErr string
	}{
		{
			name:    "empty root path",
			body:    "roots:\n  - path: \"\"\n",
			wantErr: "path must not be empty",
		},
		{
			name:    "duplicate roots",
			body:    "roots:\n  - path: /srv/music\n  - path: /srv/music/\n",
			wantErr: "already listed",
		},
		{
			name:    "nested roots",
			body:    "roots:\n  - path: /srv/music\n  - path: /srv/music/live\n",
			wantErr: "would scan the same files twice",
		},
		{
			name:    "extension without dot is normalized",
			body:    "scan:\n  extensions: [\"\"]\n",
			wantErr: "must not be empty",
		},
		{
			name:    "duplicate extensions",
			body:    "scan:\n  extensions: [.mp3, MP3]\n",
			wantErr: "already listed",
		},
		{
			name:    "negative min file age",
			body:    "scan:\n  min_file_age_seconds: -1\n",
			wantErr: "must not be negative",
		},
		{
			name:    "analyzer enabled in disabled mode",
			body:    "analyzer:\n  enabled: true\n  mode: disabled\n",
			wantErr: "requires analyzer.mode",
		},
		{
			name:    "analyzer http without endpoint",
			body:    "analyzer:\n  mode: http\n",
			wantErr: "analyzer.endpoint is required",
		},
		{
			name:    "analyzer endpoint with credentials",
			body:    "analyzer:\n  mode: http\n  endpoint: http://user:pass@example.com/analyze\n",
			wantErr: "must not embed credentials",
		},
		{
			name:    "analyzer endpoint without scheme",
			body:    "analyzer:\n  mode: http\n  endpoint: example.com/analyze\n",
			wantErr: "absolute http(s) URL",
		},
		{
			name:    "threshold out of range",
			body:    "classify:\n  auto_threshold: 1.5\n",
			wantErr: "auto_threshold",
		},
		{
			name:    "export enabled without output dir",
			body:    "export:\n  m3u8:\n    enabled: true\n    output_dir: \"\"\n",
			wantErr: "output_dir is required",
		},
		{
			name:    "export with unknown path mode",
			body:    "export:\n  xspf:\n    enabled: true\n    path_mode: magic\n",
			wantErr: "path_mode must be",
		},
		{
			name:    "sync enabled without endpoint",
			body:    "sync:\n  enabled: true\n",
			wantErr: "sync.endpoint is required",
		},
		{
			name:    "state enabled without path",
			body:    "state:\n  enabled: true\n  path: \"  \"\n",
			wantErr: "state.path is required",
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			_, err := Load(writeConfig(t, test.body))
			if err == nil {
				t.Fatal("Load() = nil, want an error")
			}
			if !strings.Contains(err.Error(), test.wantErr) {
				t.Errorf("error = %q, want it to mention %q", err, test.wantErr)
			}
		})
	}
}

func TestLoadReportsMissingExplicitFile(t *testing.T) {
	_, err := Load(filepath.Join(t.TempDir(), "absent.yaml"))
	if err == nil {
		t.Fatal("Load() = nil, want an error")
	}
	if !strings.Contains(err.Error(), "absent.yaml") {
		t.Errorf("error = %q, want it to name the missing file", err)
	}
}

func TestFindFilePrefersWorkingDirectory(t *testing.T) {
	dir := t.TempDir()
	t.Chdir(dir)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(dir, "xdg"))

	local := filepath.Join(dir, "mso.yaml")
	if err := os.WriteFile(local, []byte("scan:\n  min_file_age_seconds: 5\n"), 0o600); err != nil {
		t.Fatalf("write local config: %v", err)
	}
	xdg := filepath.Join(dir, "xdg", "mso")
	if err := os.MkdirAll(xdg, 0o750); err != nil {
		t.Fatalf("create xdg dir: %v", err)
	}
	if err := os.WriteFile(filepath.Join(xdg, "config.yaml"), []byte("roots: []\n"), 0o600); err != nil {
		t.Fatalf("write xdg config: %v", err)
	}

	found, err := FindFile()
	if err != nil {
		t.Fatalf("FindFile() = %v, want nil", err)
	}
	if found != "mso.yaml" {
		t.Errorf("FindFile() = %q, want the working-directory file first", found)
	}
}

func TestFindFileReturnsEmptyWhenNothingExists(t *testing.T) {
	dir := t.TempDir()
	t.Chdir(dir)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(dir, "xdg"))

	found, err := FindFile()
	if err != nil {
		t.Fatalf("FindFile() = %v, want nil", err)
	}
	if found != "" {
		t.Errorf("FindFile() = %q, want empty", found)
	}
}

func writeConfig(t *testing.T, body string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "mso.yaml")
	if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
		t.Fatalf("write config: %v", err)
	}
	return path
}
