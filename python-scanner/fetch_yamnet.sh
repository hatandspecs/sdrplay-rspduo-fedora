#!/usr/bin/env bash
# fetch_yamnet.sh -- download the YAMNet audio classifier for the scanner's
# experimental voice/music detection (scanner_server.py --experimental-classify).
#
# YAMNet is Google's AudioSet classifier: 521 sound classes, including
# Speech and Music, from 0.975 s of 16 kHz audio. The TFLite build is the one
# MediaPipe publishes; the class names come from the TensorFlow models repo.
# Files go in python-scanner/models/ (gitignored). Checksums are recorded on the first
# download in models/SHA256SUMS and checked on every later one.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p models
get() {   # url file
    if [ ! -s "models/$2" ]; then
        curl -fsSL --retry 3 -o "models/$2.part" "$1"
        mv "models/$2.part" "models/$2"
    fi
}
get https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite yamnet.tflite
get https://raw.githubusercontent.com/tensorflow/models/master/research/audioset/yamnet/yamnet_class_map.csv yamnet_class_map.csv
cd models
if [ -f SHA256SUMS ]; then
    sha256sum -c SHA256SUMS
else
    sha256sum yamnet.tflite yamnet_class_map.csv > SHA256SUMS
    echo "recorded checksums in python-scanner/models/SHA256SUMS"
fi
ls -l yamnet.tflite yamnet_class_map.csv
