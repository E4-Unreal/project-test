# L_DTSpace 레벨 구성 (C4 컴포넌트)

```mermaid
---
title: L_DTSpace 레벨 구성 (C4 컴포넌트)
---
flowchart TB
  main["<b>L_DTSpace</b><br/>[Component: 메인 맵]"]
  li["<b>LI_DTSpace_Building</b><br/>[Component: Level Instance]<br/>건물 1채"]
  pla["<b>BPP_DTSpace_Building</b><br/>[Component: Packed Level Actor]<br/>미생성: 묶기 함수가 Python 에 없음"]
  env["<b>Environment</b><br/>[Component: 폴더]<br/>해·하늘·안개·후처리"]
  gp["<b>Gameplay</b><br/>[Component: 폴더]<br/>PlayerStart"]
  st["<b>Structure</b><br/>[Component: 폴더]<br/>바닥·벽·천장·기둥"]
  r01["<b>R01_MonitoringRoom</b><br/>[Component: 폴더]<br/>Doors D2·D3<br/>Windows N1<br/>Lighting"]
  r02["<b>R02_TestLab</b><br/>[Component: 폴더]<br/>Doors D1<br/>Windows N2~N5<br/>Lighting"]
  main -->|배치| li
  main -->|포함| env
  main -->|포함| gp
  li -->|포함| st
  li -->|포함| r01
  li -->|포함| r02
  li -.->|묶기 막힘| pla
```
