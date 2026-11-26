"""Every text the settings app shows, in one place for a later translation.

Templates take their values with `str.format`. Labels of the model setups come
from `voxmasq.models.CHOICES` and provider names from the backend descriptors.
"""

APP_NAME = "Voxmasq"
KEYMASQ_URL = "https://github.com/nyrda/keymasq"
WEBSITE = "https://github.com/nyrda/voxmasq"
ISSUES = "https://github.com/nyrda/voxmasq/issues"

# Window and navigation
HOME = "Home"
HOME_STATUS = "Status"
RECOGNITION = "Recognition"
MENU_SETUP = "Set Up Again…"
MENU_FOLDER = "Open Settings Folder"
MENU_ABOUT = "About Voxmasq"
CLOSE_HEADING = "Stop the download?"
CLOSE_BODY = (
    "The download stops when you close Voxmasq, and continues where it stopped "
    "the next time you choose the model."
)
CLOSE_KEEP = "Keep Open"
CLOSE_STOP = "Stop and Close"

# Keymasq
KEYMASQ_MISSING = "Keymasq is not running."
KEYMASQ_MISSING_DETAIL = "Voxmasq needs it to paste and type."
KEYMASQ_DISCONNECTED = "Keymasq is not connected to its system service."
KEYMASQ_DISCONNECTED_DETAIL = "Start keymasqd, the service Keymasq installs."
KEYMASQ_CONNECTED = "Connected to Keymasq"
KEYMASQ_GET = "Get Keymasq"
KEYMASQ_CHECK = "Check Again"
KEYMASQ_CHECKING = "Checking…"
KEYMASQ_OPEN = "Open in Keymasq"
KEYMASQ_OPEN_FAILED = "Keymasq could not be opened: {error}"

# Service
SERVICE_RUNNING = "Service is running"
SERVICE_OUTSIDE = "Running outside the service"
SERVICE_OUTSIDE_DETAIL = "Started by hand, such as with voxmasq daemon in a terminal"
SERVICE_STOPPED = "Service is not running"
SERVICE_FAILED = "Service stopped with an error"
SERVICE_STARTING = "Service is starting"
SERVICE_MISSING = "Service is not installed"
SERVICE_MISMATCH = "The running service is from another Voxmasq version"
SERVICE_OUTDATED = "The service runs another Voxmasq installation"
SERVICE_OUTDATED_DETAIL = "Install it again for this one"
SERVICE_FOREIGN = "Another Voxmasq installation is running"
SERVICE_FOREIGN_DETAIL = "Stop it, then start the service of this one"
SERVICE_NO_SYSTEMD = "Voxmasq is not running"
SERVICE_NO_SYSTEMD_DETAIL = "Without a systemd user session, run voxmasq daemon yourself"
SERVICE_START = "Start"
SERVICE_RESTART = "Restart"
SERVICE_INSTALL = "Install"
SERVICE_STARTED = "The service is running"
SERVICE_FAILED_TOAST = "The service could not be started: {error}"

# Recognition, on Home and its page
LOCAL_GROUP = "On this computer"
LOCAL_DESCRIPTION = "Downloads a speech model once."
PROVIDER_GROUP = "With a provider"
PROVIDER_DESCRIPTION = "Uses your API key."
MICROPHONE_GROUP = "Microphone"
MICROPHONE_DEFAULT = "System default"
MICROPHONE_SAVED = "Microphone changed"
LOCAL_UNAVAILABLE = "This installation of Voxmasq cannot recognize speech on this computer."
MODEL_SIZE = "{size}"
MODEL_SIZE_CPU = "{size} · no GPU needed"
MODEL_DOWNLOADED = "{size} · downloaded"
MODEL_PROGRESS = "{done} of {total}"
MODEL_CHECKING = "Checking the download…"
MODEL_SHARED = "Uses the small model download"
MODEL_PARTIAL = "{done} of {total} · paused"
MODEL_FAILED = "Download failed: {error}"
MODEL_READY = "{label} is ready"
MODEL_SELECT_AFTER = "Selected when the download finishes"
MODEL_REMOVE = "Remove"
MODEL_REMOVE_HEADING = "Remove the model?"
MODEL_REMOVE_IN_USE = "Voxmasq uses it now. Dictation stops until you choose another setup."
MODEL_REMOVE_BODY = "It can be downloaded again later."
MODEL_REMOVED = "{label} removed"
DOWNLOAD = "Download"
DOWNLOAD_RESUME = "Resume"
CANCEL = "Cancel"
RETRY = "Try Again"
KEY_SAVED = "Key saved"
KEY_GET = "Get a key"
KEY_ADD = "Add Key"
KEY_CHANGE = "Change Key"
RECOGNITION_SAVED = "Recognition changed"
RECOGNITION_ON = "{label}"
RECOGNITION_NO_MODEL = "No speech model yet"
RECOGNITION_NO_KEY = "{provider} needs a key"
RECOGNITION_NO_WORKER = "Local recognition is not installed"
RECOGNITION_LOADING = "Loading the speech model"
RECOGNITION_ERROR = "Recognition failed: {error}"
RECOGNITION_DOWNLOADING = "Downloading {label}: {percent}"
RECOGNITION_CHANGE = "Change"
CONFIG_ERROR = "The settings file has an error"
CONFIG_ERROR_DETAIL = "{error}. Fix the file; nothing is changed until then."
CONFIG_RELOAD_ERROR = "{file} was not loaded: {error}"

# Add-key dialog
KEY_TITLE = "Add your {provider} key"
KEY_FIELD = "API key"
KEY_FIELD_INWORLD = "Basic credentials (Base64)"
KEY_HINT = "Paste a key from the provider's site. It's checked before saving."
KEY_REGION = "Region"
KEY_REGIONS = {"global": "Global", "eu": "Europe", "us": "United States"}
KEY_CHECK = "Check and Save"
KEY_CHECKING = "Checking the key…"
KEY_STORED = "{provider} key saved"
KEY_ENV = "{variable} is set in the environment and is used instead of a saved key."

# Correction and push-to-talk on Home
CORRECTION_ON = "Correction with {engine}"
CORRECTION_OFF = "Correction is off"
CORRECTION_OFF_DETAIL = "Text is typed live while you speak"
CORRECTION_MISSING = "{engine} is not installed"
CORRECTION_MISSING_DETAIL = (
    "Install it and log in, or turn correction off with voxmasq correction off"
)
ENGINE_NAMES = {"pi": "pi", "claude": "Claude Code", "codex": "Codex"}
PTT_HOLD = "Push-to-talk: hold {key}"
PTT_MISSING = "Push-to-talk is not set up"
PTT_MISSING_DETAIL = "Choose a key to hold while you speak"
PTT_SET_UP = "Set Up"
PTT_CHANGE = "Change Key"
PTT_ELSEWHERE = "In your own Keymasq profiles"
PTT_DISABLED = "The Voxmasq profile is turned off in Keymasq"

# Push-to-talk capture
PTT_QUESTION = "Which key do you want to hold while you speak?"
PTT_KINDS = "A keyboard key, a mouse button, or a controller button."
PTT_PRESS = "Press it now"
PTT_WAITING = "Waiting for Keymasq…"
PTT_AGAIN = "Press Another"
PTT_CREATE = "Create Profile"
PTT_SAVE = "Save"
PTT_NOTE = (
    'Creates the "Voxmasq" profile in Keymasq, active in every app. Change it later in Keymasq.'
)
PTT_CREATED = "Hold {key} to dictate"
PTT_CHANGED_BY_USER = (
    "The Voxmasq profile was changed in Keymasq, so Voxmasq leaves it alone. Change the key there."
)
PTT_UNKNOWN_HINT = "Add it in Keymasq first, or press another."
PTT_NO_DEVICES = "Keymasq lists no keyboard, mouse, or controller."
PTT_FAILED = "Keymasq could not listen for the key: {error}"
PTT_DIALOG_TITLE = "Push-to-Talk"

# Try it
TRY_TITLE = "Try it"
TRY_HINT = "Hold your push-to-talk key and say something. Nothing is pasted."
TRY_HINT_NO_KEY = "Hold the button and say something. Nothing is pasted."
TRY_HOLD = "Hold to Talk"
TRY_LISTENING = "Listening…"
TRY_STARTING = "Starting…"
TRY_FINISHING = "Finishing…"
TRY_CORRECTING = "Correcting…"
TRY_NOT_RUNNING = "Start the service to try dictation."
TRY_TAKEN = "Another program is trying dictations, such as voxmasq try. Close it to try here."
TRY_FAILED = "Dictation failed: {error}"
TRY_CANCELLED = "Dictation cancelled"
TRY_NOTHING = "Nothing was recognized"
TRY_WOULD = "Would {delivery}"
TRY_DELIVERY = {
    "paste": "paste it",
    "type": "type it",
    "clipboard": "copy it to the clipboard",
    "stdout": "print it",
    "controls": "send only keys",
    "none": "send nothing",
}
TRY_CORRECTION_FAILED = "Correction failed, so this is the draft: {error}"
TRY_WAIT_MODEL = "Waiting for the model download: {percent}"

# First run
SETUP_TITLE = "Set Up Voxmasq"
SETUP_SKIP = "Skip"
SETUP_BACK = "Back"
SETUP_CONTINUE = "Continue"
SETUP_CHECK_CONTINUE = "Check and Continue"
SETUP_FINISH = "Finish"
SETUP_STEPS = ("Keymasq", "Recognition", "Push-to-talk", "Try it")
SETUP_KEYMASQ_FOUND = "Keymasq is running"
SETUP_KEYMASQ_FOUND_DETAIL = (
    "Voxmasq pastes and types through it, and Keymasq runs your push-to-talk key."
)
SETUP_KEYMASQ_MISSING = "Voxmasq needs Keymasq"
SETUP_KEYMASQ_MISSING_DETAIL = (
    "Keymasq pastes and types the text, and runs your push-to-talk key. "
    "Install it and start it, then check again."
)
SETUP_KEYMASQ_DISCONNECTED_DETAIL = "The Keymasq session runs, but its system service keymasqd does not. Start it, then check again."
SETUP_WHERE = "Where should speech be recognized?"
SETUP_WHICH_PROVIDER = "Which provider?"
SETUP_PRESELECTED = "The download continues while you finish setup."
SETUP_TRY_TITLE = "Try it"
SETUP_TRY_DETAIL = "Hold your push-to-talk key and say something. Nothing is pasted."
SETUP_SERVICE_STARTING = "Starting Voxmasq…"
SETUP_SERVICE_FAILED = "Voxmasq could not be started: {error}"
SETUP_DONE = "Voxmasq is set up"
