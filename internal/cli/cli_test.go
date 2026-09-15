package cli

import (
	"bytes"
	"strings"
	"testing"

	"github.com/kyangconn/music-scene-organizer/internal/buildinfo"
)

func TestRunVersionFlag(t *testing.T) {
	var stdout, stderr bytes.Buffer

	if err := Run([]string{"--version"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	if got := strings.TrimSpace(stdout.String()); got != buildinfo.Version {
		t.Errorf("stdout = %q, want %q", got, buildinfo.Version)
	}
}

func TestRunHelpCommand(t *testing.T) {
	var stdout, stderr bytes.Buffer

	if err := Run([]string{"help"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	if !strings.Contains(stdout.String(), "Usage:") {
		t.Errorf("stdout = %q, want usage text", stdout.String())
	}
}

func TestRunWithoutArgumentsShowsUsage(t *testing.T) {
	var stdout, stderr bytes.Buffer

	if err := Run(nil, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	if !strings.Contains(stdout.String(), "Usage:") {
		t.Errorf("stdout = %q, want usage text", stdout.String())
	}
}

func TestRunUnknownCommandFails(t *testing.T) {
	var stdout, stderr bytes.Buffer

	err := Run([]string{"transcode"}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an unknown command")
	}
	if !strings.Contains(err.Error(), "transcode") {
		t.Errorf("error = %q, want it to name the unknown command", err)
	}
}
