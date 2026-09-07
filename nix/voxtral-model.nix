{ pkgs }:
pkgs.fetchurl {
  name = "voxtral-mini-realtime-4b-Q4_K.gguf";
  url = "https://huggingface.co/andrijdavid/Voxtral-Mini-4B-Realtime-2602-GGUF/resolve/edbd87e314ba357e2b57e9e572da6238ba78eaeb/Q4_K.gguf";
  sha256 = "7bc92ae93b4f7cac8bc2e04d82843915ac29a748ba1630e431c6ba008ec9374b";
}
