"""Original reflections and copy. Nothing here quotes film dialogue or reproduces a translation.

Each line is plain reasoning that happens to echo a theme from the Gita: act well, release the
outcome, choose between pleasant and meaningful, stay level in gain and loss. No line asks for
belief, and none shames. Keys are the moments in the product that use them.
"""
from __future__ import annotations

import datetime as dt
import hashlib

PRINCIPLES = [
    {"sa": "कर्म", "name": "Karma Yoga", "slug": "karma",
     "idea": "Give the work your full attention and hold the result lightly.",
     "practice": "Pick the next action, not the outcome. Grades and balances follow from hours you control."},
    {"sa": "विवेक", "name": "Viveka", "slug": "viveka",
     "idea": "Discernment: telling the pleasant from the meaningful, the urgent from the important.",
     "practice": "Before you add a task or buy something, ask: will this still matter in a year?"},
    {"sa": "समत्व", "name": "Samatvam", "slug": "samatvam",
     "idea": "Evenness of mind in gain and loss, praise and criticism.",
     "practice": "A bad mark and a good one are both data. Look at the pattern, then act on it."},
    {"sa": "इन्द्रिय निग्रह", "name": "Indriya Nigraha", "slug": "indriya",
     "idea": "Governing the senses so that impulse proposes and you decide.",
     "practice": "Notice the urge, name the trigger, wait ten minutes, then choose."},
    {"sa": "अभ्यास", "name": "Abhyasa", "slug": "abhyasa",
     "idea": "Steady, repeated practice is what turns intention into character.",
     "practice": "Small, daily, forgiving. Never miss twice."},
    {"sa": "वैराग्य", "name": "Vairagya", "slug": "vairagya",
     "idea": "Non-clinging: enjoying things without being owned by them.",
     "practice": "Spend on purpose, not on reflex. Keep what serves you; release what only flatters you."},
]

ONBOARDING = [
    ("धर्म", "Dharma", "You already have a responsibility to the person you are becoming. This is where you keep it."),
    ("विवेक", "Discernment", "Most days are decided by small choices between what feels good now and what matters later."),
    ("कर्म", "Disciplined action", "Do the work in front of you with full attention. Let the result arrive in its own time."),
    ("संकल्प", "Long-term purpose", "Four years is long enough to build something real, if the days are chosen well."),
]

PHILOSOPHY_LINE = "Act with Dharma. Think with discernment. Remain composed. Build with purpose."

DAWN = [
    "Choose three things that deserve your best hours. Everything else can be done well enough.",
    "The day is not yours to control, only your response to it. Begin with one clear action.",
    "You do not need motivation to start. You need a first step small enough to be embarrassing.",
    "Strength today is quiet: do the next right thing, then the one after.",
    "Decide what matters before the day decides for you.",
    "Plan lightly, act fully. A plan is a direction, not a promise.",
]
DUSK = [
    "Review the day as a witness, not a judge. What happened, what did it teach, what changes tomorrow?",
    "An honest account of today is worth more than a flattering one.",
    "Put the day down. What is finished is finished; tomorrow will have its own work.",
    "Name one thing you did well and one pattern worth changing. That is enough.",
]
DRIFT = [
    "Noticing is the skill. You wandered; you noticed; you are back. That is the practice working.",
    "Attention drifts for everyone. The strength is in how gently and how quickly you return.",
    "No judgement. Name what pulled you, then return to the one thing in front of you.",
]
FAILURE = [
    "This result is information, not a verdict. What was the cause, and what is the smallest change that addresses it?",
    "Stay level. Separate what you controlled (preparation, method, rest) from what you did not (paper, luck).",
    "Setbacks are loud at first. Wait a day, then look at the facts: what happened, why, what next?",
]
SUCCESS = [
    "Well done. Acknowledge it, thank whoever helped, and return to the work. The result was never the point, the practice was.",
    "That was earned. Notice what you did that made it possible, and keep doing that.",
    "Enjoy it briefly. Then ask what this made possible.",
]
SPEND_PAUSE = [
    "Wait ten minutes. If you still want it, and it fits the plan, it is a choice. If not, it was an urge.",
    "Money spent on reflex is a vote for your impulses. Spend on purpose, and it becomes a vote for your values.",
    "The pleasure is real and brief. Ask what this money would be doing if you left it alone.",
]
BUFFETT = [
    "Do not save what is left after spending; spend what is left after saving.",
    "Time is the friend of a good asset and the enemy of a bad habit. Both compound.",
    "Know what you understand, and stay inside it. Everything else is a guess wearing a suit.",
    "Price is what you pay. Value is what you get. Learn to tell them apart.",
    "Be wary of small, recurring costs. A leak does not announce itself.",
]
LOADING = [
    "Gathering the day's threads…",
    "Reading the field…",
    "Steadying the lamp…",
    "Drawing the line from today to later…",
]
ERRORS = {
    404: ("This path leads nowhere", "That page does not exist. Return to the sanctuary and choose again.", "सन्मार्ग"),
    403: ("Not yours to open", "You do not have access to this. Nothing was changed.", "निषेध"),
    500: ("Something slipped", "That was our fault, not yours. Nothing you entered was lost. Try once more, calmly.", "विराम"),
    "offline": ("You are offline", "Your sanctuary still works for what you have already opened. New changes will wait until you are back.", "विश्राम"),
}
EMPTY = {
    "tasks": ("A clear field", "Nothing is waiting. Choose one thing that deserves your attention and write it down."),
    "courses": ("Begin with what you study", "Add your courses so deadlines, marks and revision have a place to live."),
    "assessments": ("No assessments yet", "Add a CAT, an assignment or the FAT. Dates you can see are dates you can prepare for."),
    "topics": ("No topics to revise", "List the units of a course. Spaced recall will tell you what to revisit and when."),
    "practices": ("No practices yet", "One small practice, done daily, is worth more than five you will abandon by Friday."),
    "urges": ("No urges noted", "When the pull comes, write it down in ten seconds. Patterns show up faster than you expect."),
    "ambitions": ("A horizon waits", "Name one ambition for the next year. Then break it into milestones you can reach."),
    "reflections": ("Nothing reflected yet", "Five quiet minutes tonight is enough. Start with one honest sentence."),
    "events": ("An open day", "Nothing scheduled. Add your timetable once and it will appear every week."),
    "notifications": ("All is still", "Nothing needs your attention. That is a good state to be in."),
    "focus": ("No sessions yet", "Start with twenty-five minutes on one thing. The first session sets the tone."),
    "mentor": ("Ask anything practical", "Plan today, handle a bad result, decide on a purchase, or steady yourself before an exam."),
}


def pick(pool, seed: str | dt.date | None = None) -> str:
    """Stable choice: the same line all day for the same seed, so the interface does not flicker."""
    seed = str(seed if seed is not None else dt.date.today())
    digest = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    return pool[digest % len(pool)]


def principle(slug: str) -> dict:
    return next(p for p in PRINCIPLES if p["slug"] == slug)
