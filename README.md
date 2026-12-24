# aivo

สกิลสำหรับ Claude Code: สร้างเสียงพากย์ภาษาไทย (หรือภาษาอื่น) ด้วย Gemini TTS โดยใช้ API key ของคุณเอง ใส่ได้หลายคีย์ และสลับคีย์ให้เองเมื่อคีย์ที่ใช้อยู่โควตาเต็ม

*A Claude Code skill that makes voice-over with Gemini TTS, using your own API keys. English summary below.*

## ต้องมี

- Python 3.9 ขึ้นไป (ไม่ต้องติดตั้งไลบรารีเพิ่ม)
- Gemini API key อย่างน้อย 1 ตัว ขอได้ที่ https://aistudio.google.com/api-keys

## ติดตั้ง

วิธีง่ายสุด: วางข้อความนี้ในแชท Claude Code

> ติดตั้งสกิลจาก https://github.com/fufu4826/aivo ไว้ที่ ~/.claude/skills/aivo แล้วอ่าน SKILL.md และตั้งค่าคีย์ให้หน่อย

Claude จะเปิดไฟล์ `.env` ที่มีช่องว่าง 6 ช่องขึ้นมา ให้วางคีย์หลังเครื่องหมาย `=` แล้วกดบันทึก มีคีย์เดียวก็ใช้ได้ ช่องที่เหลือปล่อยว่างไว้

ติดตั้งเอง:

```
git clone https://github.com/fufu4826/aivo ~/.claude/skills/aivo
python ~/.claude/skills/aivo/scripts/tts.py setup
python ~/.claude/skills/aivo/scripts/tts.py check
```

(macOS และ Linux ใช้ `python3`)

## ใช้งาน

บอก Claude ได้เลย เช่น "พากย์เสียงบทนี้ให้หน่อย ขอโทนสารคดี" หรือ "คีย์ไหนยังใช้ได้บ้าง" คำสั่งทั้งหมดอยู่ใน [SKILL.md](SKILL.md)

## เรื่องคีย์

- คีย์อยู่ในเครื่องคุณที่ `~/.aivo/.env` นอกโฟลเดอร์สกิล จึงไม่ติดไปกับ git และไม่หายเมื่ออัปเดตสกิล
- สคริปต์ส่งคีย์ไปที่ Gemini API ของ Google เท่านั้น และไม่พิมพ์ค่าคีย์ออกมา
- อย่าวางคีย์ในแชท
- โควตานับตามโปรเจกต์ใน Google Cloud คีย์หลายตัวจากโปรเจกต์เดียวกันจึงใช้โควตาร่วมกัน
- การใช้งานต้องเป็นไปตาม[ข้อกำหนดของ Gemini API](https://ai.google.dev/gemini-api/terms) รวมถึงเรื่องขีดจำกัดการใช้งาน

## English

Clone the repo into `~/.claude/skills/aivo`, then run `python scripts/tts.py setup`. It creates `~/.aivo/.env` with 6 empty key slots and opens it in your text editor. Paste at least one Gemini API key, save, and run `python scripts/tts.py check`. Then ask Claude for a voice-over. Keys stay on your computer and are sent only to Google's Gemini API. Quota is counted per Google Cloud project, and your use must follow the Gemini API terms.

## License

MIT
