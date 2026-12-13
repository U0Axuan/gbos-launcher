package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPythonArchive(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "runtime")
	if unpackPython([]byte("wrong"), dest, pythonHash) == nil {
		t.Fatal("accepted bad hash")
	}
	if path := os.Getenv("GBOS_TEST_PYTHON_ZIP"); path != "" {
		data, e := os.ReadFile(path)
		if e != nil {
			t.Fatal(e)
		}
		if e := unpackPython(data, dest, pythonHash); e != nil {
			t.Fatal(e)
		}
		if !filesExist(dest, "python.exe", "python313.dll") {
			t.Fatal("missing runtime")
		}
	}
}
