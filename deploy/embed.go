// Package deploy provides the same directory reader to local and remote peers.
package deploy

import _ "embed"

//go:embed directories.py
var DirectoryReader string

//go:embed project_knowledge.py
var ProjectKnowledge string
