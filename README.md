# whytea-dielpea

### Requirements
PO Token Provider <br>
```
python -m pip install -U bgutil-ytdlp-pot-provider
```
Deno <br>
```Linux-MacOS
curl -fsSL https://deno.land/install.sh | sh
```
```Windows
irm https://deno.land/install.ps1 | iex
```
YT-DLP
```
python -m pip install yt-dlp
```


If you have standalone yt-dlp like me <br>
you are going to need to install POT provider like this
```Windows
mkdir -p "$APPDATA/yt-dlp/plugins/bgutil-ytdlp-pot-provider"

py -m pip install --no-deps \
  --target "$APPDATA/yt-dlp/plugins/bgutil-ytdlp-pot-provider" \
  bgutil-ytdlp-pot-provider==2.0.2
```
sorry idk about the Linux and MacOS version
