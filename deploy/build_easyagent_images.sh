#!/bin/bash
# Build the image-only companion from committed sources, leaving the user's CLI intact.
set -euo pipefail
src=$1
out=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git -C "$src" archive 51fe4adb1f9280cf37eaaed5f993e554f0a73503 | tar -xf - -C "$tmp"
cd "$tmp"
python3 - <<'PY'
from pathlib import Path
p=Path('sdk/runtime/agent_session.go')
s=p.read_text()
old='return ag.Prompt(ctx, ai.NewTextUserMessage(input))'
assert s.count(old)==1
p.write_text(s.replace(old,'''msg,err:=fleetUserMessage(input)
 if err!=nil{return ai.AssistantMessage{},err}
 return ag.Prompt(ctx,msg)'''))
PY
cat >sdk/runtime/fleet_images.go <<'GO'
package runtime
import("os";"encoding/json";"fmt";"net/http";"github.com/nightgopher/easyagent/sdk/ai")
func fleetUserMessage(text string)(ai.UserMessage,error){
 msg:=ai.NewTextUserMessage(text)
 var images []struct{Data []byte;MimeType string}
 if err:=json.NewDecoder(os.Stdin).Decode(&images);err!=nil{return msg,err}
 if len(images)==0 || len(images)>6{return msg,fmt.Errorf("invalid image count")}
 for _,im:=range images{
 switch im.MimeType{case "image/png","image/gif","image/jpeg","image/webp":default:return msg,fmt.Errorf("unsupported image")}
 if len(im.Data)>8<<20||http.DetectContentType(im.Data)!=im.MimeType{return msg,fmt.Errorf("invalid image")}
 msg.Content=append(msg.Content,ai.ContentBlock{Type:"image",Image:&ai.ImageBlock{MediaType:im.MimeType,Data:im.Data}})
 }
 return msg,nil
}
GO
CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o "$out" ./cmd/easyagent
