"""Your own scenes. Copy this file to Learned/3D scenes/<style>.py; Claude offers them as studio_scene in the next chat.
Each function builds its scene into an empty one. Every argument after `scene` is a knob that can be changed per render.
Ready to use: looks.py (studios, lights, plates), shots.py (rig, frame, move, fog, ground), scatter.py, ageing.py (rust, moss, snow on a material), graph.py (nodes)."""

import bpy

from graph import Graph
from looks import camera, light, studio_white

SCENES = {"ball": "one glossy ball in a white room"}  # name: what it is, in a few words
LOOPS = ()  # names of scenes that loop: they return an object whose geometry nodes have an input called Turn (0 to 1 is one round)


def ball(scene, size=1.0, colour="#d9d4cc", rough=.2):
    """A starting point: change it, or tell Claude what you want instead."""
    studio_white(scene, grid=None); light(scene, (-4, -5, 7), 600, 5, aim=(0, 0, size))
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=size, location=(0, 0, size)); o = bpy.context.object; bpy.ops.object.shade_smooth()
    g = Graph.material("Ball"); g.surface(g.node("BsdfPrincipled", Base_Color=colour, Roughness=rough, Coat_Weight=1.0)); o.data.materials.append(g.m)
    camera(scene, (0, -7 * size, 2.4 * size), (0, 0, size)); return o
