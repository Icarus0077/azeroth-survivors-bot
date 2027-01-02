"""Optional end-to-end HUD tests with Lua 5.1 and a mock of the public game API."""

import io
from pathlib import Path
import unittest

from PIL import Image, ImageDraw

from bot.zoneguide import ZONES, decode

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None


MOCK = """
now, phase, cells = 0, "playing", {}
UIParent = {GetWidth=function() return 1440 end, GetHeight=function() return 900 end}
function GetTime() return now end
function CreateFrame()
    local f = {}
    function f:SetAllPoints() end
    function f:SetFrameStrata() end
    function f:Hide() hidden=true end
    function f:Show() hidden=false end
    function f:SetScript(name,callback) step=callback end
    function f:CreateTexture()
        local cell = {}
        function cell:ClearAllPoints() end
        function cell:SetPoint(a,b,c,x,y) self.x,self.y=x,-y end
        function cell:SetWidth(w) self.w=w end
        function cell:SetHeight(h) self.h=h end
        function cell:SetTexture(r,g,b,a) self.bit=r end
        table.insert(cells,cell)
        return cell
    end
    return f
end
function AZS_GetPhase() return phase end
function AZS_GetRunTime() return now end
function AZS_GetPlayerPosition() return player end
function spawn(kind,id,x,y)
    return {anchorId=id,unitId=id,kind=kind,state="alive",runId="run",spaceId="world",mapId=1,x=x,y=y}
end
player = spawn("player",0,0,0)
AZS_ZONE = {zone="feralas"}
AZS_TOTEMS, AZS_SPELLS, AZS_UNITS, AZS_SCHEDULE = {},{},{},{}
local chest = spawn("cache",1,10,-20)
chest.id = 7
local other = spawn("cache",2,35,0)
other.id = 8
local wrong = spawn("cache",3,1,1)
wrong.spaceId = "elsewhere"
AZS_CHESTS = {wrong,other,chest}
enemies,more = {},{}
function AZS_GetWorldAnchors(query,cursor,limit)
    if cursor then return {entries=more,hasMore=false} end
    return {entries=enemies,hasMore=true,nextCursor=1}
end
"""


@unittest.skipUnless(LuaRuntime, "install lupa to run the Lua HUD simulations")
class AddonTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime()
        self.lua.execute(MOCK)
        self.lua.execute((Path(__file__).parents[1] / "addon/ZoneGuide/ZoneGuide.lua").read_text())

    def tick(self, change="", size=(1440, 900), scale=1):
        self.lua.execute("now = now + .2\n" + change + "\nstep()")
        if self.lua.globals().hidden:
            return None
        # Render the actual texture coordinates into a compressed Brave frame.
        w, h = size
        canvas = Image.new("L", (w, round(h/30)), 127)
        draw = ImageDraw.Draw(canvas)
        for cell in self.lua.globals().cells.values():
            draw.rectangle((round(scale*cell.x*w/1440), round(scale*cell.y*h/900),
                            round(scale*(cell.x+cell.w)*w/1440)-1, round(scale*(cell.y+cell.h)*h/900)-1),
                           fill=255*cell.bit)
        jpg = io.BytesIO()
        canvas.save(jpg, format="JPEG", quality=85)
        frame = Image.new("RGB", (1727, 1371))
        frame.paste(Image.open(jpg).resize((1727, round(canvas.height*1271/h)),
                                          Image.Resampling.BILINEAR), (0, 100))
        self.frame = frame
        result = decode(frame)
        self.assertIsNotNone(result)
        return result

    def test_scaled_brave_hud_and_default_hud_decode_the_same_state(self):
        for scale in (.9, .8, 1, 1.15, .925):
            with self.subTest(scale=scale):
                result = self.tick(size=(1366, 1018), scale=scale)
                self.assertEqual((result.zone, result.cache_id, result.cache),
                                 ("Feralas", 7, (18.25, -9.25)))

    def test_scaled_but_corrupt_packet_is_rejected(self):
        self.tick(size=(1366, 1018), scale=.9)
        ImageDraw.Draw(self.frame).rectangle((324, 100, 670, 106), fill="black")
        self.assertIsNone(decode(self.frame))

    def test_all_zones_jpeg_and_coordinates(self):
        for i,key in enumerate(("elwynn","duskwood","wsg","ungoro","ab","feralas","arena",
                                "sm","av","brm","scholo","aq","naxx"), 1):
            with self.subTest(key=key):
                result = self.tick(f'AZS_ZONE.zone="{key}"', size=(1280,720))
                self.assertEqual(result.zone, ZONES[i])
                self.assertEqual(result.cache_id, 7)
                self.assertEqual(result.cache, (18.25,-9.25))
                self.assertEqual(result.alternate, (0,-32))
        self.assertIsNone(self.tick('phase="paused"'))
        self.assertIsNotNone(self.tick('phase="playing"', size=(1920,1080)))

    def test_lock_survives_missing_anchor_and_chains_boss_before_elite(self):
        initial = self.tick('e=spawn("elite",1,0,-12) enemies={e}')
        self.assertEqual(initial.kind, "elite")
        absent = self.tick('b=spawn("boss",2,10,0) enemies={b}')
        self.assertEqual(absent.serial, initial.serial)
        self.assertIsNone(absent.target)
        self.assertEqual(self.tick("more={e}").target, initial.target)
        boss = self.tick('e.state="dead" more={e,spawn("elite",3,1,1)}')
        self.assertEqual((boss.serial,boss.kills,boss.kind), (2,1,"boss"))
        killed = self.tick('b.state="dead" AZS_SCHEDULE={{state="dead"},{state="up"}}')
        self.assertEqual((killed.bosses,killed.kind,killed.kills), (1,"elite",2))

    def test_live_boss_preempts_only_a_distant_guardian_and_never_credits_a_kill(self):
        guard = self.tick('g=spawn("guardian",1,0,20) enemies={g} '
                          'AZS_UNITS={{id=1,state=1,kind="guardian"}}')
        self.assertEqual(guard.kind, "guardian")
        self.assertEqual(self.tick('g.y=90').kind, "guardian")
        self.assertEqual(self.tick('g.y=24 b=spawn("boss",2,4,0) more={b}').kind, "guardian")
        self.assertEqual(self.tick('g.positionAvailable=false g.y=90').kind, "guardian")
        boss = self.tick('g.positionAvailable=true')
        self.assertEqual((boss.kind, boss.kills, boss.serial, boss.target),
                         ("boss", 0, guard.serial+1, (0, -3.75)))
        self.assertEqual(self.tick('g.y=1').kind, "boss")
        back = self.tick('b.state="dead" AZS_SCHEDULE={{state="dead"}}')
        self.assertEqual((back.kind, back.kills, back.bosses), ("guardian", 1, 1))
        final = self.tick('g.y=25 more={spawn("finalBoss",3,1,1)}')
        self.assertEqual((final.kind, final.kills), ("finalBoss", 1))

    def test_distant_elite_keeps_its_lock_until_confirmed_dead(self):
        self.tick('e=spawn("elite",1,0,-12) enemies={e}')
        self.assertEqual(self.tick('e.y=90 more={spawn("boss",2,10,0)}').kind, "elite")
        self.assertEqual(self.tick('e.state="dead"').kind, "boss")

    def test_inactive_guardian_and_wrong_map_never_override_a_chest(self):
        result = self.tick('g=spawn("guardian",1,0,-3) b=spawn("boss",2,1,1) '
                           'b.mapId=2 enemies={g,b}')
        self.assertIsNone(result.kind)
        self.assertEqual(self.tick("AZS_UNITS={{id=1,state=1,kind='guardian'}}").kind, "guardian")

    def test_replacements_count_once_during_movement_and_restart_from_zero(self):
        r = self.tick('s={key="magma_totem",cd=2} AZS_SPELLS={s} '
                      'AZS_TOTEMS={{key=s.key,count=1}}')
        self.assertEqual(r.totems, 1)
        r = self.tick('s.cd=.5 player.y=-5.5')
        self.assertEqual((r.position,r.last_totem,r.cooldown), ((5,0),(-5,0),.5))
        self.tick()
        r = self.tick('s.cd=4')
        self.assertEqual((r.totems,r.last_gap,r.last_totem), (2,5,(0,0)))
        self.assertEqual(self.tick('AZS_TOTEMS[1].count=2').totems, 2)
        self.assertEqual(self.tick('player.runId="new" AZS_TOTEMS={}').totems, 0)
