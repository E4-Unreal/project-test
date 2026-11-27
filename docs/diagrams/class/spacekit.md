# spacekit 모델 (클래스)

```mermaid
---
title: spacekit 모델 (클래스)
---
classDiagram
  class SpaceConfig {
    +space_id: str
    +asset_name: str
    +rooms: dict
    +opening_rooms: dict
    +exterior_walls: list
    +captures: list
    +load(space_dir) SpaceConfig
  }
  class Model {
    +parts: dict
    +placements: list
    +rooms: dict
    +openings: dict
    +config: SpaceConfig
    +captures: tuple
  }
  class Part {
    +name: str
    +kind: str
    +boxes: tuple
    +collision: str
    +nanite: bool
    +bounds()
  }
  class Placement {
    +label: str
    +ident: str
    +mesh: str
    +location: tuple
    +yaw: float
    +folder: str
    +movable: bool
    +attach_to: str
    +open: Pose
  }
  class Opening {
    +ident: str
    +kind: str
    +swing: str
    +room: str
  }
  class OpenPose {
    <<module open_pose>>
    +door_open_yaw(opening, side) float
    +sash_open(opening, cell, wall, room) Pose
  }
  SpaceConfig ..> Model : build_model
  Model *-- Part
  Model *-- Placement
  Model *-- Opening
  OpenPose ..> Opening
  OpenPose ..> Placement : open
```
