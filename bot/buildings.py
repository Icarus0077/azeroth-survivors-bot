"""Screen cues for avoiding entrances and finding a way back outside."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class BuildingEstimate:
    inside: bool = False
    exit_x: float | None = None
    turn_away: str | None = None
    obstacle_turn: str | None = None
    wall_side: str | None = None
    scenery: str | None = None


# Use the same HUD proportions as the minimap reader, at half resolution.
_X, _Y = np.meshgrid(np.arange(-40, 41), np.arange(-40, 41))
_R2 = _X**2 + _Y**2
_MAP_RING = (13**2 < _R2) & (_R2 < 39**2)
_ARROW = _R2 < 12**2


def _indoors(frame: np.ndarray) -> bool:
    # The Blacksmith hides terrain but keeps the bright player arrow.
    # A darkened menu or a black frame alone is not evidence of being inside.
    minimap = frame[78:159, 759:840]
    return (np.mean(minimap[_MAP_RING].max(axis=1) < 4) > .88
            and np.count_nonzero(minimap[_ARROW].min(axis=1) > 115) >= 8)


def _exit_x(frame: np.ndarray) -> float | None:
    """Look for a continuous patch of outdoor grass through a doorway."""
    view = frame[177:451, 10:854].copy()
    view[:61, :162] = 0  # damage meter
    view[:14, 713:] = 0  # minimap
    grass = cv2.inRange(cv2.cvtColor(view, cv2.COLOR_RGB2HSV), (25, 60, 21), (43, 220, 128))
    dense = cv2.boxFilter(grass, cv2.CV_32F, (17, 17)) > 109
    count, _, stats, centers = cv2.connectedComponentsWithStats(dense.astype(np.uint8))
    if count <= 1:
        return None
    best = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
    if stats[best, cv2.CC_STAT_AREA] < 1300 or stats[best, cv2.CC_STAT_HEIGHT] < 36:
        return None
    return float((centers[best, 0] + 10) / frame.shape[1])


def _low_barrier(gray: np.ndarray) -> str | None:
    """A low log or fence has a dark solid band below its long leading edge."""
    smooth = cv2.GaussianBlur(gray, (7, 7), 1.5)
    segments = cv2.HoughLinesP(cv2.Canny(smooth, 24, 55), 1, np.pi/180, 48,
                               minLineLength=120, maxLineGap=7)
    if segments is None:
        return None
    for x, y, x2, y2 in segments.reshape(-1, 4):
        if (abs(y2-y) > .45*(x2-x) or (y+y2)/2 < 80
                or x > 320 or x2 < 225):
            continue
        t = np.linspace(.1, .9, 12)
        xs, ys = (x+t*(x2-x)).astype(int), (y+t*(y2-y)).astype(int)
        if ys.max() > 175:
            continue
        above = smooth[ys-10, xs].astype(float)
        below = smooth[ys+12, xs].astype(float)
        if ((above-below > 12).mean() >= .75 and above.mean() < 160
                and below.max() <= 100 and np.abs(below-smooth[ys+30, xs]).mean() <= 12):
            # Two centre-screen announcements can blur into one long
            # horizontal ledge. Reject only the line made up of small
            # bright glyphs, leaving other barriers in the frame intact.
            if abs(y2-y) <= 8:
                strip = gray[min(y, y2)-18:max(y, y2)+6, x:x2]
                parts = cv2.connectedComponentsWithStats((strip > 150).astype(np.uint8))[2][1:]
                letters = (parts[:, 2] <= 18) & (parts[:, 3] >= 4) & (parts[:, 3] <= 18)
                if np.count_nonzero(letters) >= (x2-x) / 10:
                    continue
            return "A" if x+x2 > gray.shape[1] else "D"
    return None


def _close_slope(gray: np.ndarray) -> str | None:
    """Detect a steep surface filling the lane even without straight edges."""
    # A close rock or bank has broad bands of stretched texture instead
    # of the fine ground texture still visible on the open side. Require
    # both structure and smoothness so sky, fog and flat colours don't count.
    crop = gray[8:198].astype(np.float32)
    smooth = cv2.GaussianBlur(crop, (5, 5), 1.2)
    coarse = cv2.GaussianBlur(crop, (25, 25), 7)
    fine = cv2.GaussianBlur(np.abs(crop-smooth), (17, 17), 4)
    bands = cv2.GaussianBlur(np.abs(smooth-coarse), (17, 17), 4)
    surface = (fine < 1.6) & (bands > 1.3) & (bands > 2.65*fine) & (crop < 180)
    if surface[:, 90:450].mean() < .39:
        # A grassy bank may still have sharp detail. Its upright texture
        # dominates across the lane, unlike the foreshortened ground.
        dx = np.abs(cv2.Sobel(crop, cv2.CV_32F, 1, 0))
        dy = np.abs(cv2.Sobel(crop, cv2.CV_32F, 0, 1))
        vertical = cv2.boxFilter(dx-dy, -1, (19, 19))
        surface = vertical > .10 * cv2.boxFilter(dx+dy+.1, -1, (19, 19))
        if surface[:, 90:450].mean() < .60:
            return None
    return "A" if surface[:, :205].mean() < surface[:, -205:].mean() else "D"


def _solid_turn(frame: np.ndarray) -> str | None:
    """Look above the character for a post, a solid face or a stack of beams.

    The colour of the same kind of wall varies between maps. Look for its
    structure across the walking lane, excluding bright spells and the HUD.
    """
    view = frame[145:355, 160:704]
    gray = cv2.cvtColor(view, cv2.COLOR_RGB2GRAY)
    centre = gray[10:175, 160:384].astype(np.float32)
    across = np.abs(centre[:, 4:] - centre[:, :-4]).mean()
    along = np.abs(centre[4:] - centre[:-4]).mean()
    # Up close a broad fluted pillar fills the view and hides both edges.
    face = (1.3 < across < 9 and along < 4 and across > 1.37*along
            and 22 < centre.mean() < 175 and centre.std() > 5)
    textures = [np.abs(np.diff(strip.astype(np.float32), axis=0)).mean()
                for strip in (gray[:, :165], gray[:, -165:])]
    lines = cv2.createLineSegmentDetector().detect(gray)[0]
    left = right = 0.
    structure = False
    if lines is not None:
        x, y, x2, y2 = lines.reshape(-1, 4).T
        dx, dy = np.abs(x-x2), np.abs(y-y2)
        mx, my = (x+x2)/2, (y+y2)/2
        posts = (dy >= 43) & (dx < .28*dy)
        rails = (dx >= 64) & (dy < .32*dx)
        candidates = np.flatnonzero((posts | rails) & (my > 30))
        if candidates.size:
            # Sample on both sides of each line to reject glowing attacks.
            hot = cv2.dilate(view.max(axis=2), np.ones((9, 9), np.uint8))
            t = np.linspace(.1, .9, 9)
            sx = x[candidates, None] + t*(x2-x)[candidates, None]
            sy = y[candidates, None] + t*(y2-y)[candidates, None]
            lit = hot[sy.astype(int), sx.astype(int)] > 185
            candidates = candidates[lit.mean(axis=1) < .35]
            central = candidates[np.abs(mx[candidates]-272) < 110 + .5*dx[candidates]]
            uprights = central[posts[central]]
            beams = central[rails[central]]
            structure = bool(
                (len(uprights) >= 2 and np.ptp(mx[uprights]) > 14)
                or (len(beams) >= 2 and np.ptp(my[beams]) > 12 and dx[beams].max() > 95)
                or (len(uprights) and len(beams) and dy[uprights].max() > 55))
            if (len(uprights) and dy[uprights].max() > 75
                    and min(textures) < 2 and max(textures) > 3.5):
                face = True
            for i in candidates:
                weight = max(dx[i], dy[i])
                if mx[i] < 272:
                    left += weight
                else:
                    right += weight
    if not (face or structure):
        return _low_barrier(gray) or _close_slope(gray)
    if face and abs(textures[0] - textures[1]) > 1.5:
        # A visible open flank usually has more ground texture than a pillar.
        return "A" if textures[0] > textures[1] else "D"
    return "A" if left < right else "D"


def _wall_profile(frame: np.ndarray) -> tuple[str | None, bool]:
    """Find a tall surface on a flank and check whether it reaches the lane."""
    # Compare corresponding 16px tiles above and beside the player. A wall
    # has stretched texture through much of the same column. Grass has fine
    # detail, while a flash or a flat UI panel has too little usable texture.
    gray = cv2.cvtColor(frame[192:432, 96:768], cv2.COLOR_RGB2GRAY).astype(np.float32)
    tiles = gray.reshape(15, 16, 42, 16)
    light = tiles.mean(axis=(1, 3))
    across = np.abs(np.diff(tiles, axis=3)).mean(axis=(1, 3))
    down = np.abs(np.diff(tiles, axis=1)).mean(axis=(1, 3))
    surface = ((light > 20) & (light < 210) & (across + down > .22)
               & (down < 1.25) & (across < 2.8))
    columns = surface.sum(axis=0) >= 9
    left = np.count_nonzero(columns[:15])
    right = np.count_nonzero(columns[-15:])
    if max(left, right) < 8 or abs(left - right) < 6:
        return None, False
    # A pillar can fill the lane above the player's shoulders even if
    # the avatar obscures the lower rows. Check the nearer half of the lane.
    lane = slice(15, 21) if left > right else slice(21, 27)
    blocked = np.count_nonzero(columns[lane]) >= 3 or surface[:11, lane].mean() > .5
    return ("left" if left > right else "right"), bool(blocked)


def _near_scenery(view: np.ndarray) -> str | None:
    """Check one half of the walking lane, outer edge to centre."""
    gray = cv2.cvtColor(view, cv2.COLOR_RGB2GRAY)
    lines = cv2.createLineSegmentDetector().detect(gray)[0]
    if lines is None:
        return None
    x, y, u, v = lines.reshape(-1, 4).T
    dx, dy = np.abs(u-x), np.abs(v-y)
    mx, my = (x+u)/2, (y+v)/2
    candidates = np.flatnonzero(((dy >= 40) & (dx < .4*dy)) |
                                ((dx >= 40) & (dy < .55*dx)))
    if len(candidates) < 2:
        return None
    # A trunk can stand inside an orange ring. Discard glowing lines
    # individually so a ground spell doesn't hide the rest of the tree.
    t = np.linspace(.08, .92, 9)
    xs = x[candidates, None] + t*(u-x)[candidates, None]
    ys = y[candidates, None] + t*(v-y)[candidates, None]
    glow = cv2.dilate(view.max(axis=2), np.ones((7, 7), np.uint8))
    hot = glow[ys.astype(int), xs.astype(int)] > 185
    candidates = candidates[hot.mean(axis=1) <= .35]
    posts = candidates[dy[candidates] > dx[candidates]]
    rails = candidates[dy[candidates] < dx[candidates]]
    for index, i in enumerate(posts):
        for j in posts[index+1:]:
            width = abs(mx[i]-mx[j])
            height = max(dy[i], dy[j])
            if not (12 <= width <= 88 and abs(my[i]-my[j]) <= .5*height):
                continue
            if abs((x[i]-u[i])/(y[i]-v[i]) - (x[j]-u[j])/(y[j]-v[j])) > .19:
                continue
            cx, cy = (mx[i]+mx[j])/2, (my[i]+my[j])/2
            offset = view.shape[1] - cx
            if offset > 300:
                continue
            # Two edges with a continuation above or below a branch.
            if height >= 62 and offset < 177 and cy < 128:
                if any(k not in (i, j) and abs(mx[k]-cx) < max(45, width)
                       and abs(my[k]-cy) >= 50 and my[k] < 203 for k in posts):
                    return "tree"
            # Low crates enter at the feet. Require two distinct rims by
            # the posts and stay clear of the player's armour in the middle.
            if offset > 110 and cy >= 140 and height >= 49:
                top, bottom = min(y[i], v[i], y[j], v[j]), max(y[i], v[i], y[j], v[j])
                beams = [k for k in rails if abs(mx[k]-cx) < 125
                         and min(abs(my[k]-top), abs(my[k]-bottom)) < 48]
                if len(beams) >= 2 and np.ptp(my[beams]) > 16:
                    return "crate"
    return None


def _outside(frame: np.ndarray, in_river: bool) -> BuildingEstimate:
    if in_river:
        return BuildingEstimate()
    side, blocked = _wall_profile(frame)
    turn = None if blocked else _solid_turn(frame)
    if side and (blocked or turn):
        turn = "A" if side == "right" else "D"
    if not side and not turn:
        left = _near_scenery(frame[155:480, 60:432])
        right = _near_scenery(cv2.flip(frame[155:480, 432:804], 1))
        if bool(left) != bool(right):
            return BuildingEstimate(obstacle_turn="D" if left else "A",
                                    wall_side="left" if left else "right", scenery=left or right)
    return BuildingEstimate(obstacle_turn=turn, wall_side=side)


def detect_building(image: Image.Image, *, in_river: bool = False) -> BuildingEstimate:
    frame = cv2.resize(np.asarray(image), (864, 686), interpolation=cv2.INTER_AREA)
    if _indoors(frame):
        return BuildingEstimate(inside=True, exit_x=_exit_x(frame))

    # Exclude HUD edges. A broad muted facade plus long upright posts and
    # beams distinguishes the doorway from a gray path, water or small props.
    view = frame[126:442, 186:678]
    hsv = cv2.cvtColor(view, cv2.COLOR_RGB2HSV)
    wall = cv2.inRange(hsv, (0, 0, 23), (179, 42, 155))
    if np.mean(wall[:230, 110:382]) < .4 * 255:
        return _outside(frame, in_river)
    lines = cv2.createLineSegmentDetector().detect(cv2.cvtColor(view, cv2.COLOR_RGB2GRAY))[0]
    if lines is None:
        return _outside(frame, in_river)
    x1, y1, x2, y2 = lines.reshape(-1, 4).T
    dx, dy = np.abs(x2 - x1), np.abs(y2 - y1)
    posts = (dy >= 47) & (dx < .31 * dy)
    beams = (dx >= 60) & (dy < .55 * dx)
    if not np.any(posts) or (np.count_nonzero(beams) < 2 and np.count_nonzero(posts) < 3):
        return _outside(frame, in_river)
    # Rock faces beside the river form vertical edges too. During a river
    # escape require a post and two fairly level beams before turning away.
    if in_river and (not np.any(posts & (dx < .15 * dy))
                     or np.count_nonzero(beams & (dy < .23 * dx)) < 2):
        return BuildingEstimate()
    # Turn toward the side with less wall. Recheck before walking forward.
    direction = "A" if wall[:230, :200].mean() < wall[:230, -200:].mean() else "D"
    return BuildingEstimate(turn_away=direction)
