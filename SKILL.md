---
name: vroid-retarget-pipeline
description: Reusable Mixamo / Uthana -> VRoid retarget-and-bake pipeline using retarget_vroid.py in Blender 5.2+ via Blender MCP.
---

# VRoid Retarget & Bake Pipeline

Use [retarget_vroid.py](retarget_vroid.py) whenever retargeting Mixamo FBX or Uthana FBX/GLB motions onto a VRoid (`J_Bip_*`) armature in Blender.

## Why this pipeline exists
VRoid `.vrm` armatures have vertical (`+Z`) bone tails and often face `+Y` while Mixamo rigs face `-Y`. Standard `WORLD`-space `Copy Rotation` constraints twist VRoid arms backward. `retarget_vroid.py` transfers **world-space rest-pose delta rotations** (`delta_world = R_src_pose @ R_src_rest⁻¹`) onto each VRoid bone's world rest orientation, plus hip-height-scaled root translation.

## Workflow
1. **Import & Preview (Middle Frame)**
   ```python
   import sys, importlib
   sys.path.insert(0, r"c:\Users\saumy\OneDrive\Desktop\animationBLEND")
   import retarget_vroid; importlib.reload(retarget_vroid)

   vroid = bpy.data.objects["Armature"]
   src = retarget_vroid.import_motion_source(r"path\to\motion.fbx", fps=30)
   info = retarget_vroid.transfer_motion_to_vroid(vroid, src, preview_only=True)
   ```
2. **Visual Verification Gate**
   - Call `look(mode="angles", views=["front", "three_quarter"], target=["Armature"], shading="material")` at `info["mid_frame"]`.
   - Confirm arms are at the sides, knees bend forward, and feet are grounded before baking.
3. **Bake, Push to NLA & Clean Up**
   ```python
   res = retarget_vroid.transfer_motion_to_vroid(
       vroid, src, action_name="Walk_01", push_to_nla=True
   )
   retarget_vroid.cleanup_source_rig(src)
   ```
   - `push_to_nla=True` appends each baked Action onto its own `CLIP_<action_name>` NLA track after existing strips so multiple clips can be sequenced without overwriting earlier animations.
