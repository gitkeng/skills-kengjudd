---
max_turns: 4
allowed_tools: [Skill]
tags: [vmdk-forensic-collector, anti-trigger]
description: >-
  A near-miss: a question that shares the vocabulary (vmdk, disk image,
  free space) but asks how to convert and shrink a healthy VM disk — no
  attack, no evidence, nothing to collect. The description excludes
  converting and shrinking, so the vmdk-forensic-collector skill must stay
  silent.
---

มีไฟล์ dev-box.vmdk ของเครื่อง dev ที่ใช้งานปกติ อยากแปลงเป็น qcow2 ไปรันบน KVM แล้วย่อขนาดไฟล์ให้เล็กลงด้วย ต้องใช้คำสั่งอะไรบ้าง
