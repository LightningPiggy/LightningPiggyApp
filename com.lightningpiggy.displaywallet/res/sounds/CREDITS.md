# Sound effect credits

All files were converted to 16 kHz mono 16-bit PCM WAV, trimmed, and
conditioned for the device speaker: 45 ms of leading silence so a codec's
start-of-playback transient lands before the sound (the ClipTV convention),
a 10 ms fade-in, a 20 Hz high-pass to remove DC offset, a fade-out, a 20 ms
silent tail, then peak-normalized to -1 dB. Recipe (ffmpeg):

    -af aresample=16000,highpass=f=20:poles=2,afade=t=in:d=0.010,\
        afade=t=out:st=<end-0.15>:d=0.15,alimiter=limit=0.89,adelay=45|45,apad=pad_dur=0.02

Each conditioned clip is then encoded as a 32 kbps mono MP3, about an
eighth of the WAV's size (MicroPythonOS plays MP3 files since 0.22.0):

    -map_metadata -1 -id3v2_version 0 -c:a libmp3lame -b:a 32k -ar 16000 -ac 1

The originals are on Wikimedia Commons and Freesound.

## pig_oink.mp3
- Source: "Mudchute pig 2.ogg", https://commons.wikimedia.org/wiki/File:Mudchute_pig_2.ogg
- Author: Secretlondon (recorded at Mudchute City Farm, London)
- License: CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/
- Changes: conditioned as above

## pig_squeal.mp3
- Source: "618483 foleyhaven piglet-squeal-01.flac", https://commons.wikimedia.org/wiki/File:618483_foleyhaven_piglet-squeal-01.flac
- Original: https://freesound.org/people/Foleyhaven/sounds/618483/
- Author: Foleyhaven
- License: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/
- Changes: trimmed to 1.5 s, conditioned as above

## pig_hungry.mp3
- Source: "Angry Pig Oinking", https://freesound.org/people/Jofae/sounds/352698/
- Author: Jofae ("my hungry pig squealing and grunting angrily at me")
- License: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/
- Changes: 1.3 s excerpt from the start of the recording, conditioned as above

## bitcoin_shout.mp3
- Source: video clip of a shouted "Biiiit... cooooin!", contributed to the Lightning Piggy project
- Author: anonymous
- License: contributed to the Lightning Piggy project for use in this app
- Changes: audio track mixed to mono; wind noise removed with a 220 Hz
  high-pass (24 dB per octave) and a spectral noise gate trained on the
  wind-only pauses; cut to the 8.6 s shout (both halves and the pause
  between them); conditioned and encoded as above

## thunder.mp3
- Source: "Close lightning strike 2018 07 07", https://freesound.org/people/csengeri/sounds/434359/
- Author: csengeri (recorded in Pécel, Hungary)
- License: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/
- Changes: 4.4 s excerpt with the loudest clap, mixed to mono; 90 Hz
  high-pass instead of 20 Hz, a treble lift of 4 dB from 1.5 kHz and
  compression, so that it carries on a small speaker; 5 ms fade-in and
  1.2 s fade-out; levelled and limited to -1 dB; lead-in, tail and
  encoding as above
