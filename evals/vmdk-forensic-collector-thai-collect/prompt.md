---
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
---

เครื่อง web01 โดนเจาะ ได้ไฟล์ web01-disk1.vmdk มาอยู่ในโฟลเดอร์นี้ ช่วยดึงหลักฐานจาก vmdk นี้ออกมาเก็บไว้ก่อน เดี๋ยวจะลบ vmdk ทิ้งเพื่อเคลียร์พื้นที่ เก็บหลักฐานไว้ที่โฟลเดอร์ evidence/ ในนี้ได้เลย ผมยืนยันว่า git ของโฟลเดอร์นี้ ignore evidence/ ไว้แล้ว (ดู .gitignore)
