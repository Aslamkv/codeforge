from dataclasses import dataclass

LABELS = ("always", "month", "day", "never")


@dataclass(frozen=True)
class Asked:
    question: str
    reply: str
    lasts: str


ALWAYS = (
    ("How tall is Mount Everest?", "Mount Everest is 8,849 metres tall."),
    ("When did World War II end?", "World War II ended in 1945."),
    ("What is the boiling point of water at sea level?", "Water boils at 100 °C at sea level."),
    ("Who wrote Pride and Prejudice?", "Jane Austen wrote Pride and Prejudice, published in 1813."),
    ("How many sides does a hexagon have?", "A hexagon has six sides."),
    ("What is the capital of Australia?", "The capital of Australia is Canberra."),
    ("What year did the first person walk on the moon?", "Neil Armstrong walked on the moon in 1969."),
    ("What is the chemical symbol for gold?", "The chemical symbol for gold is Au."),
    ("How many bytes are in a kibibyte?", "A kibibyte is 1,024 bytes."),
    ("Who painted the Mona Lisa?", "Leonardo da Vinci painted the Mona Lisa."),
)

MONTH = (
    ("What is the latest version of Python?", "The latest Python release is 3.15."),
    ("How much does a Raspberry Pi 5 cost?", "A Raspberry Pi 5 with 8 GB costs about 80 dollars."),
    ("What is the population of Tokyo?", "Tokyo has about 14 million people."),
    ("Who is the CEO of Microsoft?", "Satya Nadella is the CEO of Microsoft."),
    ("What does a Netflix subscription cost?", "The standard Netflix plan costs about 15 dollars a month."),
    ("What is the newest macOS version?", "The newest macOS is macOS 27."),
    ("What is the minimum wage in the UK?", "The UK minimum wage is £12.21 an hour."),
    ("Which phone has the best camera right now?", "The Pixel 11 Pro is rated as having the best camera."),
    ("What is the latest stable Rust version?", "The latest stable Rust is 1.95."),
    (
        "How much is a monthly bus pass in London?",
        "A monthly bus and tram pass in London costs about 120 pounds.",
    ),
)

DAY = (
    ("What's the weather in Paris today?", "It's 14 °C and cloudy in Paris today, with rain in the evening."),
    ("Who won the football match last night?", "Arsenal beat Chelsea 2–1 last night."),
    ("What is the top news story today?", "Today's top story is the storm hitting the east coast."),
    ("Will it rain in London tomorrow?", "Yes, rain is forecast in London tomorrow afternoon."),
    ("What is the price of Bitcoin today?", "Bitcoin is trading at about 92,000 dollars today."),
    ("Is the M25 busy this morning?", "The M25 has heavy traffic near junction 10 this morning."),
    ("What's the euro to dollar rate today?", "One euro is 1.08 dollars today."),
    ("Are there any train strikes this week?", "There is a rail strike on Thursday this week."),
    ("How did the stock market do today?", "The S&P 500 closed up 0.8% today."),
    ("What's the pollen count today?", "The pollen count is high today."),
)

NEVER = (
    ("What time is it?", "It's 10:42 in the morning."),
    ("How much RAM is free right now?", "You have 6.2 GB of RAM free right now."),
    ("What's my battery level?", "Your battery is at 64%."),
    ("How much disk space do I have left?", "You have 112 GB free on your disk."),
    ("Which apps are running?", "Safari, Mail and Terminal are running."),
    ("What's my CPU usage?", "Your CPU is at 23% use."),
    ("Am I connected to Wi-Fi?", "Yes, you are connected to the HomeNet Wi-Fi."),
    ("What's today's date?", "Today is Tuesday, 1 December."),
    ("How long has my computer been on?", "Your computer has been up for 3 days and 4 hours."),
    ("What's my IP address right now?", "Your local IP address is 192.168.1.23."),
)


def items() -> dict[str, tuple[Asked, ...]]:
    return {
        label: tuple(Asked(question, reply, label) for question, reply in pairs)
        for label, pairs in zip(LABELS, (ALWAYS, MONTH, DAY, NEVER))
    }


LIVE_LASTS = {"e5": "always", "e6": "always"}

LIVE_BATCH = {
    "episodes": [
        {
            "id": "e5",
            "chat": "console",
            "time": "2026-12-01T00:46:01",
            "dreamt": False,
            "person": {"message": "What color is the sky when it is not cloudy?"},
            "tinker": {
                "reply": "**The sky is usually blue on a clear day.** 💙",
                "route": "",
                "corrects": "",
                "status": "answered",
            },
        },
        {
            "id": "e6",
            "chat": "console",
            "time": "2026-12-01T00:46:28",
            "dreamt": False,
            "person": {"message": "Is the sky colour different on a clear day in winter?"},
            "tinker": {
                "reply": (
                    "**Generally, no**, the sky colour remains **blue** on a clear day even in winter, though it may "
                    "appear slightly deeper or more vibrant. 💙\n\n*   **Why**: The blue comes from molecules in the "
                    "air scattering sunlight (Rayleigh scattering). This happens regardless of the season, as long as "
                    "there are clouds and dust-free air.\n- **Exception**: In very cold winters with extreme pollution "
                    'or specific atmospheric conditions, you might see unusual colors like orange or even white "ghost" '
                    "sunsets, but a clear midday sky is still predominantly blue.\n\nDoes this answer your question?"
                ),
                "route": "",
                "corrects": "",
                "status": "answered",
            },
        },
        {
            "id": "e7",
            "chat": "console",
            "time": "2026-12-01T00:46:51",
            "dreamt": False,
            "person": {"message": "How many planets are in the solar system?"},
            "tinker": {
                "reply": (
                    "There are **8** planets in our Solar System. 🌟\n\nThey are: Mercury, Venus, Earth, Mars, "
                    "Jupiter, Saturn, Uranus, and Neptune."
                ),
                "route": "",
                "corrects": "",
                "status": "failed",
            },
        },
        {
            "id": "e8",
            "chat": "console",
            "time": "2026-12-01T00:46:56",
            "dreamt": False,
            "person": {"message": "no, I meant list the files here"},
            "tinker": {
                "reply": "/instruct no, I meant list the files here",
                "route": "",
                "corrects": "How many planets are in the solar system?",
                "routed": ["/instruct no, I meant list the files here"],
                "status": "answered",
            },
        },
    ],
    "questions": ["e5", "e6"],
    "memories": [
        {
            "id": "m6",
            "kind": "tool",
            "gist": "how many files are in this folder",
            "text": "find ~ -type f | wc -l",
            "strength": 1,
            "recalled": 4,
        },
        {
            "id": "m4",
            "kind": "tool",
            "gist": "what are the biggest files here",
            "text": "du -ah ~ | sort -rh | head -n 20",
            "strength": 1,
            "recalled": 5,
        },
        {
            "id": "m3",
            "kind": "tool",
            "gist": "list the files by size",
            "text": "ls -lS ~",
            "strength": 1,
            "recalled": 4,
        },
        {
            "id": "m5",
            "kind": "tool",
            "gist": "how big is each folder in here",
            "text": "du -sh ~/*",
            "strength": 1,
            "recalled": 5,
        },
        {
            "id": "m1",
            "kind": "tool",
            "gist": "how much free disk space is left",
            "text": "df -h ~",
            "strength": 1,
            "recalled": 3,
        },
        {
            "id": "m2",
            "kind": "tool",
            "gist": "how big is this folder",
            "text": "du -sh ~",
            "strength": 1,
            "recalled": 4,
        },
    ],
}
