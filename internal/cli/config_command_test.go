package cli

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRunConfigShowsEffectiveSwitches(t *testing.T) {
	path := writeConfigFile(t, `
roots:
  - path: /srv/music
export:
  m3u8:
    enabled: true
    output_dir: playlists
    path_mode: relative
`)

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"config", "--config", path}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}

	out := stdout.String()
	for _, want := range []string{
		"Configuration",
		"/srv/music (recursive)",
		"m3u8=enabled (dir=playlists, path_mode=relative)",
		"xspf=disabled",
		"sync",
		"endpoint=(unset)",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output does not contain %q:\n%s", want, out)
		}
	}
}

func TestRunConfigWithoutFileReportsDefaults(t *testing.T) {
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	t.Chdir(t.TempDir())

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"config"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	if !strings.Contains(stdout.String(), "built-in defaults") {
		t.Errorf("output does not mention built-in defaults:\n%s", stdout.String())
	}
}

func TestRunConfigRejectsUnexpectedArgument(t *testing.T) {
	var stdout, stderr bytes.Buffer

	err := Run([]string{"config", "extra"}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an unexpected argument")
	}
	if !strings.Contains(err.Error(), "extra") {
		t.Errorf("error = %q, want it to name the argument", err)
	}
}

func TestRunConfigSurfacesInvalidConfiguration(t *testing.T) {
	path := writeConfigFile(t, "sync:\n  enabled: true\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"config", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an invalid configuration")
	}
	if !strings.Contains(err.Error(), "sync.endpoint") {
		t.Errorf("error = %q, want it to explain the invalid switch", err)
	}
}

func TestRunHelpListsEveryCommand(t *testing.T) {
	var stdout, stderr bytes.Buffer

	if err := Run([]string{"help"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	for _, cmd := range commandTable() {
		if !strings.Contains(stdout.String(), cmd.name) {
			t.Errorf("usage does not list command %q:\n%s", cmd.name, stdout.String())
		}
	}
}

func writeConfigFile(t *testing.T, body string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "mso.yaml")
	if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
		t.Fatalf("write config: %v", err)
	}
	return path
}
