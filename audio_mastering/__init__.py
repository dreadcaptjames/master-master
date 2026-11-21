"""Offline audio mastering workstation.

The package is organised into independent layers:

* DSP and measurement: ``analysis``, ``dynamics``, ``equalization``,
  ``compression``, ``limiting``, ``stereo``, ``enhancement``, ``spectrum``
* Decision making: ``engine``, ``candidates``, ``adaptive``
* Verification and output: ``quality_control``, ``export``, ``reports``
* Playback: ``audition``
* Infrastructure: ``audio_io``, ``ffmpeg_manager``, ``settings``, ``themes``,
  ``paths``, ``jobs``, ``desktop``
* User interface: ``gui`` (PySide6)
"""

__version__ = "1.0.0"
APP_NAME = "Audio Mastering"
APP_ID = "audio-mastering"
ORG_NAME = "AudioMastering"

__all__ = ["__version__", "APP_NAME", "APP_ID", "ORG_NAME"]
