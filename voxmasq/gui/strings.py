"""Every text the settings app shows, in one place for a later translation.

Templates take their values with `str.format`. Labels of the model setups come
from `voxmasq.models.CHOICES`, and provider and model names, consoles, and key
pages from the backend descriptors. Links to the docs come from
`voxmasq.doclinks`.
"""

APP_NAME = "Voxmasq"
KEYMASQ_URL = "https://github.com/nyrda/keymasq"
WEBSITE = "https://github.com/nyrda/voxmasq"
ISSUES = "https://github.com/nyrda/voxmasq/issues"

# Choosing a model or microphone
PICKER_SEARCH = "Search"
PICKER_CURRENT = "Current choice"
PICKER_MORE = "{count} more match. Type more words to narrow the list."
PICKER_NONE = "Nothing matches."
PICKER_OTHERS = "Other"
PICKER_COUNT_ONE = "1 model"
PICKER_COUNT = "{count} models"

# Window and navigation
HOME = "Home"
HOME_STATUS = "Status"
TRANSCRIPTION = "Transcription"
MENU_MAIN = "Main Menu"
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
KEYMASQ_MISSING = "Keymasq is not running"
KEYMASQ_MISSING_DETAIL = "Voxmasq needs it to paste and type."
KEYMASQ_DISCONNECTED = "Keymasq is not connected to its system service"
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

# Transcription, on Home and its page
LOCAL_GROUP = "On this computer"
LOCAL_DESCRIPTION = "Downloads a speech model once."
LOCAL_ABOUT = (
    "Qwen3-ASR by Alibaba’s Qwen team. Runs offline, your audio never leaves your computer."
)
LOCAL_DOCS = "About local models"
PROVIDER_GROUP = "With a provider"
PROVIDER_DESCRIPTION = "Uses an API key or your Codex login."
PROVIDER_ABOUT = (
    "Click a name for settings. Use the circle to choose where your audio goes. "
    "API charges or plan limits apply."
)
PROVIDER_DOCS = "About providers and privacy"
PROVIDER_KEY_SAVED = "{model} · key saved"
PROVIDER_NO_KEY = "{model} · no key yet"
PROVIDER_USE = "Use {model} with {provider}"
PROVIDER_OPTION = "{detail} · {value}"
PROVIDER_MODEL = "Model"
PROVIDER_CONSOLE = "Console"
PROVIDER_DOCS_LINK = "Guide"
PROVIDER_MODELS_TITLE = "Vercel AI Gateway Model"
PROVIDER_MODELS_LOADING = "Reading Vercel AI Gateway’s model catalog…"
PROVIDER_MODELS_FAILED = "The model catalog cannot be read: {error}"
PROVIDER_MODELS_NOTE = "The streaming transcription models in Vercel AI Gateway’s public catalog."
PROVIDER_MODEL_SAVED = "Vercel AI Gateway uses {model}"
PROVIDER_MODEL_UNLISTED = "Not in the catalog now"
MICROPHONE_GROUP = "Microphone"
MICROPHONE_CHANGE = "Change…"
MICROPHONE_DEFAULT = "System default"
MICROPHONE_DEFAULT_ITEM = "Using {name}"
MICROPHONE_LEVEL = "Input level"
MICROPHONE_DEFAULT_DETAIL = "Follows the microphone chosen in your system’s sound settings"
MICROPHONE_LOADING = "Looking for microphones…"
MICROPHONE_TAG_DEFAULT = "Default"
MICROPHONE_UNLISTED = "Not connected now"
MICROPHONE_NONE = "PipeWire lists no microphones."
MICROPHONE_FAILED = "{error}. Is PipeWire running?"
MICROPHONE_SAVED = "Microphone changed"
LOCAL_UNAVAILABLE = "This installation of Voxmasq cannot transcribe on this computer."
MODEL_SIZE = "{kind} · {size}"
MODEL_SIZE_CPU = "{kind} · {size} · no GPU needed"
MODEL_DOWNLOADED = "{kind} · {size} · downloaded"
MODEL_PROGRESS = "{done} of {total}"
MODEL_CHECKING = "Checking the download…"
MODEL_SHARED = "Uses the small model download"
MODEL_PARTIAL = "{done} of {total} · paused"
MODEL_FAILED = "Download failed: {error}"
MODEL_REMOVE = "Remove"
MODEL_REMOVE_HEADING = "Remove the model?"
MODEL_REMOVE_IN_USE = "Voxmasq uses it now. Dictation stops until you choose another setup."
MODEL_REMOVE_BODY = "It can be downloaded again later."
MODEL_REMOVED = "{label} removed"
DOWNLOAD = "Download"
DOWNLOAD_RESUME = "Resume"
CANCEL = "Cancel"
RETRY = "Try Again"
KEY_ADD = "Add Key…"
KEY_CHANGE = "Change Key…"
KEY_REMOVE = "Remove Key"
KEY_REMOVE_HEADING = "Remove the {provider} key?"
KEY_REMOVE_BODY = "You can add it again later."
KEY_REMOVE_IN_USE = (
    "Voxmasq transcribes with {provider} now. Dictation stops until you add a key "
    "again or choose another way to transcribe."
)
KEY_REMOVED = "{provider} key removed"
TRANSCRIPTION_SAVED = "Transcription changed"
TRANSCRIPTION_NO_MODEL = "No speech model yet"
TRANSCRIPTION_NO_KEY = "{provider} needs a key"
TRANSCRIPTION_NO_WORKER = "Local transcription is not installed"
TRANSCRIPTION_LOADING = "Loading the speech model"
TRANSCRIPTION_ERROR = "Transcription failed: {error}"
TRANSCRIPTION_DOWNLOADING = "Downloading {label}: {percent}"
CONFIG_ERROR = "The settings file has an error"
CONFIG_ERROR_DETAIL = "{error}. Fix the file; nothing is changed until then."
CONFIG_RELOAD_ERROR = "{file} was not loaded: {error}"

# Setting up a provider
KEY_FIELD = "API key"
KEY_FIELD_INWORLD = "Basic credentials (Base64)"
KEY_DOCS = "About {provider} in Voxmasq"
KEY_SIGN_UP = "Sign up or sign in at {site}"
KEY_PASTE = "Paste it here. Voxmasq checks it with {provider} before saving."
# Where each provider runs the model, and how to create a key there, after signing in.
PROVIDER_HOSTING = {
    "voxtral-api": "Hosted by Mistral, globally or in the EU or US.",
    "openai-api": "Hosted by OpenAI.",
    "gemini-api": "Hosted by Google.",
    "openai-responses": "OpenAI receives audio, spelling hints and instruction prompts. Text arrives once you stop.",
    "muse-api": "Hosted by Meta.",
    "inworld-api": "Hosted by Inworld.",
    "vercel-api": "Through Vercel AI Gateway, which passes your audio to the model’s maker.",
}
PROVIDER_KEY_STEP = {
    "voxtral-api": "Create an API key under API Keys",
    "openai-api": "Create a secret key on the API keys page",
    "gemini-api": "Create an API key in Google AI Studio",
    "openai-responses": "Create a secret key with access to the selected audio model",
    "muse-api": "Create an API key",
    "inworld-api": "Create an API key with speech-to-text access, and copy its Basic (Base64) credentials",
    "vercel-api": "Create an API key under AI Gateway, API Keys",
}
KEY_REGION = "Region"
CODEX_PLAN = "{model} · ChatGPT plan"
CODEX_UPLOAD = "Sends audio at stop using your Codex login."
CODEX_AUDIO = "{model} · Sends audio at stop using your ChatGPT plan. Requires codex login."
CODEX_LOGIN = "Install Codex and run codex login with ChatGPT."
PROVIDER_SPEED = "Speed"
RESPONSES_SPEED = "Fast requests priority processing and can cost more."
OPENAI_MODEL_TITLE = "{provider} Audio Model"
RESPONSES_MODEL_HINT = "Enter a Responses API model ID that supports audio input and text output."
CODEX_MODEL_HINT = "Models that accept audio with your ChatGPT login."
CODEX_MODEL_MISSING = "Codex doesn’t list this model for audio. Select a different model."
CODEX_MODEL_EMPTY = "Codex didn’t list any audio models. Check your login and Codex version."
CODEX_SPEED_LOADING = "Checking audio models and speeds…"
CODEX_SPEED_FAILED = "Couldn’t check audio models. Reopen this row to retry. {error}"
CODEX_SPEED_USAGE = "Higher speeds use more of your ChatGPT plan."
CODEX_SPEED_STANDARD = "Codex only offers Standard for this model."
CODEX_SPEED_FALLBACK = "{saved} is saved but unavailable. Codex will use {fallback}."
KEY_REGIONS = {"global": "Global", "eu": "Europe", "us": "United States"}
KEY_SMART = "Smart Transcription"
KEY_SMART_ABOUT = (
    "Google cleans up the final text, removing fillers and applying spoken corrections. "
    "Meant for live typing with correction off, since it also drops spoken instructions."
)
KEY_SMART_SAVED = "Smart transcription turned {state}"
KEY_CHECK = "Check and Save"
KEY_CHECKING = "Checking the key…"
KEY_STORED = "{provider} key saved"
KEY_ENV = "{variable} is set in the environment and is used instead of a saved key."

# Correction and push-to-talk on Home
CORRECTION_ON = "Correction with {engine}"
CORRECTION_OFF = "Correction is off"
CORRECTION_OFF_DETAIL = "Text is typed live while you speak"
CORRECTION_MISSING = "{engine} is not installed"
CORRECTION_MISSING_DETAIL = "Install it and log in, or turn correction off on the Correction page"
ENGINE_NAMES = {
    "pi": "pi",
    "claude": "Claude Code",
    "codex": "Codex",
}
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
TRY_ENTER = "Would {delivery} and press Enter"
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
SETUP_STEPS = ("Keymasq", "Transcription", "Push-to-talk", "Correction", "Try it")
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
SETUP_WHERE = "Where should speech be transcribed?"
SETUP_PRESELECTED = "The download continues while you finish setup."
SETUP_DELIVERY = "How should your words appear?"
SETUP_CORRECT = "Correct the text and follow spoken instructions"
SETUP_CORRECT_DETAIL = "Say “Good morning, send” to paste “Good morning” and press Enter."
SETUP_LIVE = "Type as I speak"
SETUP_LIVE_DETAIL = "Words appear as they’re recognized. Spoken instructions stay in the text."
SETUP_NO_ENGINE = "Install pi, Claude Code, or Codex for correction. You can do this later."
SETUP_INSTALL_ENGINE = "How to set up correction"
SETUP_AUDIO_LOCAL = "Audio stays on this device."
SETUP_AUDIO_HOSTED = "{provider} receives your audio and any supported vocabulary hints."
SETUP_ONE_PASS = (
    "Correction uses the same request and includes your instruction phrases and prompts."
)
SETUP_CHECK_PRIVACY = (
    "Your correction provider receives text, vocabulary hints, trigger phrases and prompts. "
    "The check uses a sample sentence."
)
SETUP_LIVE_LOCAL = "Your audio and text stay on this device."
SETUP_SWITCH_LOCAL = "Waiting for the local model to replace your previous speech provider…"
SETUP_RETRY = "Try Again"
SETUP_WITHOUT = "Continue Without Correction"
SETUP_EXAMPLE = "Try saying “Good morning, send”. No text or keys will be sent to another app."
SETUP_PLAIN_EXAMPLE = "Try saying “Good morning”. Nothing will be typed into another app."
SETUP_TRY_TITLE = "Try it"
SETUP_SERVICE_STARTING = "Starting Voxmasq…"
SETUP_SERVICE_FAILED = "Voxmasq could not be started: {error}"

# Pages added after Home and Transcription
CORRECTION = "Correction"
INSTRUCTIONS = "Instructions"
VOCABULARY = "Vocabulary"
OUTPUT = "Output"
MENU_CONFIG = "Open Config File"
SAVE = "Save"
OPEN_FILE = "Open File"
ADD = "Add"
CHANGE = "Change"
NOT_RUNNING_HINT = "Start the service to use this."

# Correction
CORRECTION_SWITCH = "Correct the text before it’s delivered"
ONE_PASS_DETAIL = (
    "The dictation model returns text after you stop. With correction on, it also applies instructions in "
    "the same request. The engine below is used for text-only tools."
)
ONE_PASS_OFF = "The transcript arrives after you stop."
CORRECTION_SWITCH_DETAIL = (
    "Off: text is typed live while you speak, and instructions with a prompt don’t work"
)
CORRECTION_ENGINE = "Engine"
CORRECTION_ENGINE_DETAIL = "Install one and log in to it. Voxmasq uses your login."
ENGINE_INSTALLED = "Installed"
ENGINE_MISSING = "Not installed"
ENGINE_INSTALL = "How to install"
ENGINE_URLS = {
    "claude": "https://docs.anthropic.com/en/docs/claude-code",
    "codex": "https://developers.openai.com/codex/cli",
    "pi": "https://github.com/badlogic/pi-mono",
}
# The order engines are listed in.
ENGINE_ORDER = ("claude", "codex", "pi")
CORRECTION_MODEL = "Model"
MODEL_CHOOSE = "Choose a model"
MODEL_BROWSE = "Browse all models"
PI_DEEPSEEK = "fireworks/accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast"
SETUP_DEEPSEEK = "DeepSeek V4.1 Flash Ultra Fast on Fireworks"
SETUP_DEEPSEEK_DETAIL = "Fastest in our tests (0.33 s median). Fireworks bills per use."
SETUP_DEEPSEEK_SELECT = "Use DeepSeek"
MODEL_RECOMMENDATIONS = {
    PI_DEEPSEEK: "Fastest tested",
    "openai-codex/gpt-6.1-terra": "ChatGPT plan",
    "anthropic/claude-sonnet-5-5": "High accuracy",
}
MODEL_DEFAULT = "Engine default"
MODEL_DEFAULT_DETAIL = "{model}, Voxmasq’s choice for {engine}"
MODEL_DEFAULT_ROW = "Engine default: {model}"
MODEL_LOADING = "Asking {engine} for its models…"
MODEL_OTHER = "Other model ID"
MODEL_OTHER_HINT = "Any model {engine} accepts, as you would pass it to {engine}."
CORRECTION_SPEED = "Speed"
CORRECTION_SPEED_DETAIL = "OpenAI’s service tier. Faster tiers use more of your plan."
SPEEDS = {"standard": "Standard", "fast": "Fast", "ultrafast": "Ultrafast"}
CORRECTION_CHECK = "Check Correction"
CORRECTION_CHECK_DETAIL = (
    "Corrects a short sentence with {engine} and {model}. "
    "Check it after you change the engine or the model."
)
CORRECTION_CHECK_BUTTON = "Check"
CORRECTION_UNCHECKED = "Not checked yet"
CORRECTION_UNCHECKED_DETAIL = "Takes a few seconds"
CORRECTION_CHECKING = "Checking…"
CORRECTION_CHECKING_DETAIL = "Asking {engine} to correct a sentence"
CORRECTION_WORKS = "Correction works"
CORRECTION_WORKS_DETAIL = "{model} corrected it in {seconds:.1f} s: “{text}”"
CORRECTION_FAILS = "Correction failed"
CORRECTION_OTHER = (
    "The service still used {engine} with {model}, so it has not applied your change yet. "
    "Check again in a moment, or see Home if this stays."
)
CORRECTION_CHANGED = "Correction changed"

# Instructions
INSTRUCTIONS_DETAIL = "Say one at the start or end of a dictation to wrap or change the text."
INSTRUCTION_NEW = "New"
INSTRUCTION_RESTORE = "Restore Shipped"
INSTRUCTION_RESTORED = "Restored {names}"
INSTRUCTION_NOT_SPOKEN = "Not spoken"
INSTRUCTION_ALWAYS = "Always"
INSTRUCTION_AT_END = "{phrases} at the end"
INSTRUCTION_DOES = {
    "discard": "discards the dictation",
    "prompt": "changes the text",
    "paste": "pastes",
    "type": "types",
    "clipboard": "only copies",
    "keys": "presses keys",
}
INSTRUCTION_PASTES_WITH = "pastes with {keys}"
INSTRUCTION_TERMS = "terms: {terms}"
EDITOR_TERMS = "Term Lists"
EDITOR_TERMS_DETAIL = "Merge these term lists when this instruction applies via --with or Always."
EDITOR_TERMS_NONE = "Create term lists on the Vocabulary page to attach them here."
INSTRUCTION_UNREADABLE = (
    "The settings have an error, so instructions can’t be edited until it is fixed."
)
TEST_TITLE = "Test"
TEST_HINT = "Type a dictation to see which instructions apply. The engine’s provider receives it."
TEST_FIELD = "Dictation"
TEST_RUNNING = "Correcting…"
TEST_NONE = "No instruction matched"
TEST_MATCHED = "Matched {instructions}"
TEST_CHOSEN_SLOT = "{name} · {slots}"
TEST_FAILED = "Correction failed: {error}"

# The instruction editor
EDITOR_NEW = "New Instruction"
EDITOR_NAME = "Name"
EDITOR_SAY = "Say"
EDITOR_SAY_DETAIL = "A word in braces, such as {language}, stands for what you say there."
EDITOR_PHRASE = "Phrase"
EDITOR_ADD_PHRASE = "Add Phrase"
EDITOR_REMOVE_PHRASE = "Remove phrase"
EDITOR_AT = "Said at the"
EDITOR_AT_START = "Start"
EDITOR_AT_END = "End"
EDITOR_AT_PROMPT = "Always at the start when changing the text"
EDITOR_PROMPT = "Change the text"
EDITOR_PROMPT_DETAIL = (
    "A rule for the correction model, such as “Translate the text into {language}.” "
    "Leave it empty to keep the text as it is."
)
EDITOR_DELIVERY = "Deliver"
EDITOR_INSERT = "Deliver by"
EDITOR_INSERTS = {"": "Default", "paste": "Paste", "type": "Type", "clipboard": "Copy"}
EDITOR_PASTE_DEFAULT = "The one in Output"
EDITOR_PASTE_OWN = "For this instruction"
EDITOR_PASTE_RESET = "Use the one in Output"
EDITOR_BEFORE = "Keys before the text"
EDITOR_AFTER = "Keys after the text"
KEY_PRESETS = {
    "": "None",
    "<enter>": "Enter",
    "<shortcut:shift+enter>": "Shift+Enter",
    "<tab>": "Tab",
}
KEY_CUSTOM = "Other"
KEY_CONTROLS = "Keymasq controls, such as <shortcut:ctrl+l><wait:100>"
EDITOR_ALWAYS = "Apply to every dictation"
EDITOR_ALWAYS_DETAIL = "Without saying it"
EDITOR_WAIT = "Wait until I stop speaking"
EDITOR_WAIT_DETAIL = "Changes the whole dictation at once, for text that must stay together"
EDITOR_DISCARD = "Discard the dictation"
EDITOR_DISCARD_DETAIL = "Saying it drops what you said. Nothing is pasted or sent."
EDITOR_FILE = "More settings"
EDITOR_FILE_DETAIL = "Key timing per instruction is set in instructions.toml"
EDITOR_DELETE = "Delete Instruction"
EDITOR_DELETE_HEADING = "Delete {name}?"
EDITOR_DELETE_BODY = "It stays deleted."
EDITOR_DELETE_KEY_BODY = "It stays deleted, and its own key is removed."
DELETE = "Delete"
EDITOR_DELETED = "{name} deleted"
EDITOR_SAVED = "{name} saved"
EDITOR_KEY_STAYED = "Its own key stays: {error}"

# Own key
OWN_KEY = "Own key"
OWN_KEY_ROW = "Dictate with this instruction applied"
OWN_KEY_NONE = "Hold a key of its own instead of push-to-talk"
OWN_KEY_UNSAVED = "Save the instruction first"
OWN_KEY_OTHER_CONFIG = (
    "Own keys dictate with the default settings; open Voxmasq without --config to set one"
)
OWN_KEY_BOUND = "Hold {key}"
OWN_KEY_UNBOUND = "The superkey has no key yet"
OWN_KEY_THEIRS = "Set up in Keymasq as {superkey}"
OWN_KEY_CREATE = "Create Superkey…"
OWN_KEY_EDIT = "Change…"
OWN_KEY_TITLE = "Own Key"
OWN_KEY_INTRO = (
    "Creates the superkey “{superkey}” in Keymasq. Holding it dictates with "
    "{name} applied, like push-to-talk."
)
OWN_KEY_VALUES = "Values"
OWN_KEY_VALUES_DETAIL = "What the words in braces stand for with this key"
OWN_KEY_PRESS = "Key"
OWN_KEY_PRESS_DETAIL = "Optional. Bind it in the Voxmasq profile, or bind it yourself in Keymasq."
OWN_KEY_LISTEN = "Press a Key"
OWN_KEY_SAVE = "Create"
OWN_KEY_REMOVE = "Remove Superkey"
OWN_KEY_SAVED = "{superkey} is ready"
OWN_KEY_REMOVED = "{superkey} removed"
OWN_KEY_CHANGED = "Change it in Keymasq."

# Vocabulary
TERMS = "Term Lists"
TERMS_DETAIL = "Spelling hints in terms/*.txt. The default list always applies."
TERM_LIST = "List"
TERM_LIST_DEFAULT = "{name} (default)"
TERM_LIST_DEFAULT_DETAIL = "Included in every dictation"
TERM_LIST_EXTRA_DETAIL = "Add on demand: voxmasq start --terms {name}"
TERM_LIST_NEW = "New List"
TERM_LIST_NEW_TITLE = "New Term List"
TERM_LIST_NEW_BODY = "Use letters, digits, - and _. Saved as terms/<name>.txt."
TERM_LIST_NAME = "List name"
TERM_LIST_CREATE = "Create"
TERM_LIST_CREATED = "Created term list {name}"
TERM_LIST_RENAME = "Rename…"
TERM_LIST_RENAME_TITLE = "Rename “{name}”"
TERM_LIST_RENAMED = "Renamed term list to {name}"
TERM_LIST_SET_DEFAULT = "Set as Default"
TERM_LIST_DEFAULT_SET = "{name} is now the default term list"
TERM_LIST_DELETE = "Delete List"
TERM_LIST_DELETE_HEADING = "Delete “{name}”?"
TERM_LIST_DELETE_BODY = "Removes terms/{name}.txt and its {count} term(s)."
TERM_LIST_DELETE_EMPTY = "Removes the empty file terms/{name}.txt."
TERM_LIST_DELETED = "Deleted term list {name}"
TERM_LIST_ACTIONS = "List actions"
TERM_ADD = "Add a term"
TERM_REMOVE = "Remove {term}"
TERMS_NONE = "No terms yet"
TERM_SUGGEST = "Suggest…"
SUGGEST_TITLE = "Suggest Terms"
SUGGEST_LIST = "Target list"
SUGGEST_TOPIC = "Topic or app"
SUGGEST_TOPIC_DETAIL = (
    "Describe the game, codebase, tools, or domain. The correction engine suggests "
    "names and jargon speech recognizers often mishear."
)
SUGGEST_TOPIC_PLACEHOLDER = "World of Warcraft Mythic+, raids, and popular addons"
SUGGEST_RUN = "Suggest"
SUGGEST_RUNNING = "Asking {engine}…"
SUGGEST_RESULTS = "Suggested Terms"
SUGGEST_RESULTS_DETAIL = "Remove any terms you do not want before adding them."
SUGGEST_COUNT = "{count} term(s) ready to add"
SUGGEST_NONE = "No new terms suggested."
SUGGEST_ADD = "Add {count} Terms"
SUGGEST_ADD_ONE = "Add 1 Term"
SUGGEST_ADDED = "Added {count} term(s) to {name}"
SUGGEST_FAILED = "Suggestion failed: {error}"
SUGGEST_NO_ENGINE = "Install or configure a correction engine on the Correction page first."
SUGGEST_LIST_FULL = "Term list “{name}” is already at the {limit}-term limit."
REPLACEMENTS = "Replacements"
REPLACEMENTS_DETAIL = "Always rewrite a phrase the recognizer gets wrong."
REPLACEMENT = "{source} → {target}"
REPLACEMENT_REMOVE = "Remove {source} → {target}"
REPLACEMENTS_NONE = "No replacements yet"
REPLACEMENT_HEARD = "Heard"
REPLACEMENT_WRITTEN = "Written"
VOCABULARY_UNREADABLE = "Vocabulary has an error: {error}"
TEACH_ROW = "Teach a word"
TEACH_ROW_DETAIL = "Say it a few times, and Voxmasq suggests replacements for what it heard"
TEACH_BUTTON = "Teach…"
VOCABULARY_TEST = "Test"
VOCABULARY_TEST_FIELD = "Type a sentence"
VOCABULARY_TEST_SAME = "Nothing is replaced"

# Teaching a word
TEACH_TITLE = "Teach a Word"
TEACH_WORD = "Word, as it should be written"
TEACH_INTRO = (
    "Say it three times and once in a sentence, then mark what was misheard. "
    "Audio is not saved; a provider receives it like a dictation."
)
TEACH_START = "Start"
TEACH_CONNECTING = "Starting training…"
TEACH_SAY = "Say “{word}”"
TEACH_SENTENCE = "Use “{word}” in a sentence"
TEACH_STEP = "{step} of {steps}"
TEACH_RECORD = "Record"
TEACH_STOP = "Stop"
TEACH_LISTENING = "Listening…"
TEACH_FINISHING = "Finishing…"
TEACH_MARK = "Tap the misheard words"
TEACH_NOTHING = "Nothing was recognized. Record again or skip."
TEACH_SAME = "Already written right, no rule needed"
TEACH_MAPPED = "“{source}” already becomes “{target}”"
TEACH_AGAIN = "Record Again"
TEACH_SKIP = "Skip"
TEACH_USE = "Use"
TEACH_REVIEW = "Keep these replacements?"
TEACH_BROAD = "Short or common, so it may also replace words you meant"
TEACH_NONE = "No new replacements. Nothing is saved."
TEACH_SAVED = "{count} replacements saved"
TEACH_SAVED_ONE = "Replacement saved"
TEACH_FAILED = "Training failed: {error}"
TEACH_DONE = "Done"

# Output
DELIVERY_GROUP = "Delivery"
INSERT_ROW = "Put the text in by"
INSERTS = {"paste": "Paste", "type": "Type", "clipboard": "Copy only"}
PASTE_SHORTCUT = "Paste shortcut"
TRAILING_SPACE = "Add a space after the text"
OVERLAY_GROUP = "Overlay"
OVERLAY_SHOW = "Show the draft while recording"
OVERLAY_POSITION = "Position"
POSITIONS = {"top": "Top", "bottom": "Bottom"}
NOTIFICATIONS_GROUP = "Notifications"
NOTIFICATIONS_SHOW = "Show desktop notifications"
OUTPUT_SAVED = "Output changed"
SHORTCUT_TITLE = "Paste Shortcut"
SHORTCUT_PRESS = "The shortcut that pastes in your applications. Click it, then press another."
SHORTCUT_LISTEN = "Press a shortcut"
SHORTCUT_WAITING = "Press the shortcut…"
SHORTCUT_FIELD = "Or type it, such as ctrl+v"
SHORTCUT_INVALID = "Write modifiers and a key, such as shift+insert"

# The AppImage: installing it and its updates
MENU_UPDATES = "Updates…"
INSTALL_CHECKING = "Checking this AppImage…"
INSTALL_TITLE = "Install Voxmasq"
INSTALL_BODY = (
    "Voxmasq installs for your user account, without administrator rights. It copies "
    "itself into your home folder, adds the voxmasq command and the menu entry, and "
    "starts the background service that dictates when you hold your key. It keeps "
    "itself up to date from signed releases."
)
INSTALL_WHERE = "The voxmasq command goes to {wrapper}."
INSTALL_NOT_ON_PATH = "That folder is not on your PATH, so terminals will not find voxmasq there."
INSTALL_MISSING_TOOLS = (
    "Install these programs with your distribution's package manager first: {tools}."
)
INSTALL = "Install"
INSTALL_QUIT = "Quit"
INSTALL_CONTINUE = "Continue Without Installing"
INSTALLED_TITLE = "Voxmasq {version} is installed"
INSTALLED_BODY = "Open it from your application menu, or here. You can delete this AppImage file."
INSTALLED_OPEN = "Open Voxmasq"
INSTALLED_AGAIN = "Install Again"
OTHER_TITLE = "Voxmasq {installed} is installed"
OTHER_BODY = (
    "This AppImage is Voxmasq {version}. Open the installed version, or install this "
    "one in its place. Your settings, credentials, and models stay either way."
)
OTHER_OPEN = "Open Voxmasq {installed}"
OTHER_INSTALL = "Install {version}"
INSTALL_FAILED_STATUS = "This AppImage cannot report its installation: {error}"
INSTALLING = "Installing Voxmasq"
INSTALL_DONE = "Voxmasq is installed"
INSTALL_DONE_BODY = (
    "Open it to finish setting up. From now on, start Voxmasq from your application "
    "menu. You can delete this AppImage file."
)
INSTALL_FAILED = "Installation failed"
UPDATING = "Updating Voxmasq"
UPDATE_DONE = "Voxmasq is updated"
UPDATE_DONE_BODY = "The background service runs the new version. Restart this window to use it too."
UPDATE_FAILED = "Update failed"
STARTING = "Starting…"
DETAILS = "Details"
BACK = "Back"
RESTART = "Restart Voxmasq"
UPDATES_TITLE = "Updates"
UPDATES_INSTALLED = "Installed version"
UPDATES_CHECKING = "Checking for updates…"
UPDATES_AVAILABLE = "Voxmasq {version} is available"
UPDATES_AVAILABLE_DETAIL = "You have {installed}."
UPDATES_CURRENT = "Voxmasq {version} is up to date"
UPDATES_FAILED = "Could not check for updates"
UPDATES_UNCHECKED = "Voxmasq {version}"
UPDATES_UNCHECKED_DETAIL = "Voxmasq checks for a new release once a day."
UPDATES_PENDING = "The last update did not finish"
UPDATES_PENDING_DETAIL = "Update again to write the voxmasq command, menu entry, and service."
UPDATES_RESTART_FAILED = "The installed Voxmasq cannot be started: {error}"
UPDATES_NO_KEY = "This build does not update itself"
UPDATES_NO_KEY_DETAIL = "Download new releases from GitHub."
UPDATES_MISSING_TOOLS = "Updates need {tools}"
UPDATES_MISSING_TOOLS_DETAIL = "Install them with your distribution's package manager."
UPDATES_CHECK = "Check Now"
UPDATES_RETRY = "Try Again"
UPDATES_UPDATE = "Update"
UPDATES_OPEN = "Update…"
UPDATES_NOTES = "Release Notes"
UPDATES_NOTES_LOADING = "Reading the release notes…"
UPDATES_NOTES_MISSING = "The release notes cannot be read here. They are on GitHub."
UPDATES_ON_GITHUB = "Open on GitHub"
UPDATES_BUSY = "Wait until Voxmasq has finished installing."
