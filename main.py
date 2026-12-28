import os, asyncio, yt_dlp
from urllib.parse import urlparse
from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus
from pytgcalls import PyTgCalls, idle, filters as call_filters
from pytgcalls.types import MediaStream

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]

bot = Client("bot", API_ID, API_HASH, bot_token=os.environ["BOT_TOKEN"])
user = Client("user", API_ID, API_HASH, session_string=os.environ["SESSION"])
call = PyTgCalls(user)

queues = {}  # chat_id: [abhi wala, agla, ...]
locks = {}
YT = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}

START_TEXT = """🎵 VC Music Bot

Main Telegram group ki voice chat mein YouTube se gaane bajata hoon.

✨ Features
• Naam ya YouTube link se gaana
• Queue aur agla gaana apne aap
• Thumbnail ke saath gaane ki details

⚙️ Kaise use karein
1. Mujhe group mein add karke admin banao
2. Assistant account ko bhi add karo
3. Voice chat start karo
4. /play kesariya bhejo

📜 Sab ke liye
/play naam ya link - gaana bajao
/queue - queue dekho
/start - ye jaankari

👑 Sirf admin
/playforce naam - turant bajao
/skip - agla gaana
/pause - roko
/resume - wapas chalao
/stop - band karo"""

def lock(chat_id):
    return locks.setdefault(chat_id, asyncio.Lock())

def fetch(query):
    if query.startswith("http"):
        if urlparse(query).hostname not in YT:
            raise ValueError("Sirf YouTube link chalega")
    else:
        query = f"ytsearch1:{query}"
    opts = {"format": "bestaudio/best", "quiet": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as y:
        v = y.extract_info(query, download=False)
    if "entries" in v:
        if not v["entries"]:
            raise ValueError("Gaana nahi mila")
        v = v["entries"][0]
    return v

def details(s):
    return (f"🎵 {s['title']}\n"
            f"👤 {s['channel']}\n"
            f"⏱ {s['duration']}\n"
            f"🙋 {s['by']}\n"
            f"🔗 {s['link']}")

async def make_song(m):
    query = m.text.split(maxsplit=1)[1]
    v = await asyncio.to_thread(fetch, query)
    return {
        "title": v.get("title", "Unknown"),
        "channel": v.get("channel") or "Unknown",
        "duration": v.get("duration_string") or "Live",
        "link": v.get("webpage_url"),
        "thumb": v.get("thumbnail"),
        "by": m.from_user.first_name if m.from_user else "Admin",
    }

async def start_current(chat_id):
    q = queues.setdefault(chat_id, [])
    while q:
        s = q[0]
        try:
            v = await asyncio.to_thread(fetch, s["link"])
            await call.play(chat_id, MediaStream(v["url"], video_flags=MediaStream.Flags.IGNORE))
        except Exception as e:
            await bot.send_message(chat_id, f"❌ {s['title']}: {e}")
            q.pop(0)
            continue
        text = "▶️ Now Playing\n\n" + details(s)
        try:
            await bot.send_photo(chat_id, s["thumb"], caption=text)
        except Exception:
            await bot.send_message(chat_id, text)
        return
    try:
        await call.leave_call(chat_id)
    except Exception:
        pass

async def is_admin(m):
    if m.sender_chat and m.sender_chat.id == m.chat.id:
        return True
    if not m.from_user:
        return False
    member = await bot.get_chat_member(m.chat.id, m.from_user.id)
    return member.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)

@bot.on_message(filters.command(["start", "help"]))
async def start(_, m):
    await m.reply(START_TEXT)

@bot.on_message(filters.command(["play", "playforce"]) & filters.group)
async def play(_, m):
    force = m.command[0].lower() == "playforce"
    if len(m.command) < 2:
        return await m.reply("Likho: /play gaane ka naam ya YouTube link")
    if force and not await is_admin(m):
        return await m.reply("Sirf admin")
    msg = await m.reply("🔎 Dhoondh raha hoon...")
    try:
        song = await make_song(m)
    except Exception as e:
        return await msg.edit(f"❌ {e}")
    async with lock(m.chat.id):
        q = queues.setdefault(m.chat.id, [])
        if force and q:
            q[0] = song
        else:
            q.append(song)
        if force or len(q) == 1:
            await start_current(m.chat.id)
            await msg.delete()
        else:
            await msg.edit(f"➕ Queue #{len(q) - 1}\n\n{details(song)}")

@bot.on_message(filters.command(["skip", "stop", "pause", "resume"]) & filters.group)
async def control(_, m):
    if not await is_admin(m):
        return await m.reply("Sirf admin")
    cmd, chat_id = m.command[0].lower(), m.chat.id
    async with lock(chat_id):
        q = queues.get(chat_id)
        if not q:
            return await m.reply("Kuch nahi chal raha")
        try:
            if cmd == "skip":
                q.pop(0)
                await m.reply("⏭ Skip")
                await start_current(chat_id)
            elif cmd == "stop":
                q.clear()
                await call.leave_call(chat_id)
                await m.reply("⏹ Band")
            elif cmd == "pause":
                await call.pause(chat_id)
                await m.reply("⏸ Pause")
            else:
                await call.resume(chat_id)
                await m.reply("▶️ Resume")
        except Exception as e:
            await m.reply(f"❌ {e}")

@bot.on_message(filters.command("queue") & filters.group)
async def show_queue(_, m):
    q = queues.get(m.chat.id)
    if not q:
        return await m.reply("Queue khali hai")
    lines = [f"{'▶️' if i == 0 else i} {s['title']} ({s['duration']})" for i, s in enumerate(q[:11])]
    await m.reply("\n".join(lines))

@call.on_update(call_filters.stream_end())
async def ended(_, update):
    async with lock(update.chat_id):
        q = queues.get(update.chat_id)
        if q:
            q.pop(0)
            await start_current(update.chat_id)

async def main():
    await bot.start()
    await call.start()
    await idle()

asyncio.get_event_loop().run_until_complete(main())