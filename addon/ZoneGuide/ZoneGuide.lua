-- Read-only HUD for the browser client. No saved variables or game inputs.
local driver = CreateFrame("Frame", nil, UIParent)
local frame = CreateFrame("Frame", nil, UIParent)
frame:SetAllPoints(UIParent)
frame:SetFrameStrata("TOOLTIP")
local cells, bits = {}, {}
local floor, min, max = math.floor, math.min, math.max
local function mod(x, base) return x - floor(x / base) * base end
local function byte(x) return min(255, max(0, floor(x + .5))) end
local zones = {elwynn=1, duskwood=2, wsg=3, ungoro=4, ab=5, feralas=6,
               arena=7, sm=8, av=9, brm=10, scholo=11, scholomance=11, aq=12, naxx=13}
local kinds = {elite=1, guardian=2, boss=3, finalBoss=4}
local query = {kinds={"elite","guardian","boss","finalBoss"}}
local run, lastUpdate, width, height

-- A small 64 by 4 strip above the target portrait. Black/white survives
-- screenshot compression. Its location scales with the game viewport.
local function layout()
    width, height = UIParent:GetWidth(), UIParent:GetHeight()
    local w, h = width / 288, height / 192
    for i=0,255 do
        local cell = cells[i] or frame:CreateTexture(nil, "OVERLAY")
        cell:ClearAllPoints()
        cell:SetPoint("TOPLEFT", UIParent, "TOPLEFT", (60 + mod(i,64))*w, -floor(i/64)*h)
        cell:SetWidth(w)
        cell:SetHeight(h)
        cells[i] = cell
    end
end

local function draw(data)
    if width ~= UIParent:GetWidth() or height ~= UIParent:GetHeight() then layout() end
    local a,b = 0,0
    for i=1,30 do
        a = mod(a + data[i], 255)
        b = mod(b + a, 255)
    end
    data[31], data[32] = a,b
    for i=1,32 do
        local value = data[i]
        for j=7,0,-1 do
            local index, bit = (i-1)*8 + j, mod(value,2)
            if bits[index] ~= bit then
                cells[index]:SetTexture(bit, bit, bit, 1)
                bits[index] = bit
            end
            value = floor(value/2)
        end
    end
end

local function vector(p, t)
    if not t or t.positionAvailable == false or not t.x or not t.y
       or t.runId ~= p.runId or t.spaceId ~= p.spaceId or t.mapId ~= p.mapId then return end
    -- World coordinates are north and west in yards. Map is east and south in metres.
    return (p.y-t.y)*.9144, (p.x-t.x)*.9144
end

local function point(p)
    return {x=p.x,y=p.y,runId=p.runId,mapId=p.mapId,spaceId=p.spaceId}
end

local function distance2(p, t)
    local x,y = vector(p,t)
    if x then return x*x + y*y end
end

local function chests(p)
    local first,second,near,far
    for _,c in ipairs(AZS_CHESTS or {}) do
        local d = distance2(p,c)
        if d and (not near or d < near) then
            second,far,first,near = first,near,c,d
        elseif d and (not far or d < far) then
            second,far = c,d
        end
    end
    return first,second
end

-- Only the exact life we engaged counts as a kill. Leave a distant
-- guardian for a live boss once it is outside the acquisition radius.
local guardReach2 = 22*22
local function targets(p)
    local awake, cursor, locked, boss, elite, near, page = {}
    for _,u in ipairs(AZS_UNITS or {}) do
        if u.kind == "guardian" and u.state == 1 then awake[u.id] = true end
    end
    repeat
        page = AZS_GetWorldAnchors(query,cursor,256)
        if not page or page.overflowed or not page.entries then return nil end
        for _,e in ipairs(page.entries) do
            if e.anchorId and e.runId == p.runId and e.spaceId == p.spaceId and e.mapId == p.mapId then
                if e.anchorId == run.lock then locked = e end
                if e.state == "alive" then
                    if e.kind == "boss" or e.kind == "finalBoss" then
                        if not boss or (boss.kind == "finalBoss" and e.kind == "boss") then boss = e end
                    elseif e.kind == "elite" or (e.kind == "guardian" and awake[e.unitId]) then
                        local d = distance2(p,e)
                        if d and d <= guardReach2 and (not near or d < near) then elite,near = e,d end
                    end
                end
            end
        end
        cursor = page.nextCursor
        if page.hasMore and not cursor then return nil end
    until not page.hasMore
    if run.lock then
        if not locked then return nil end
        if locked.state == "dead" then
            run.kills = run.kills + 1
        else
            local d = boss and locked.kind == "guardian" and distance2(p,locked)
            if not d or d <= guardReach2 then return locked end
        end
        run.lock,run.kind = nil,0
    end
    local target = boss or elite
    if target then
        run.lock,run.kind = target.anchorId,kinds[target.kind]
        run.serial = mod(run.serial,255)+1
    end
    return target
end

local function totems(p,time)
    local counts, cd, nextCast = {},{},255
    for _,t in ipairs(AZS_TOTEMS or {}) do counts[t.key] = t.count end
    for _,s in ipairs(AZS_SPELLS or {}) do
        if s.key == "magma_totem" or s.key == "searing_totem" then
            cd[s.key] = s.cd
            if s.cd then nextCast = min(nextCast,byte(10*s.cd)) end
        end
    end
    for key,count in pairs(counts) do
        local added = count - (run.counts[key] or 0)
        -- A recast can replace an old totem at the cap. The cooldown
        -- and active list may update on successive frames, count it once.
        local reset = cd[key] and run.cd[key] and cd[key] > run.cd[key]+.25
        if (added > 0 or reset) and time - (run.cast[key] or -10) > .45 then
            run.total = run.total + max(added,1)
            run.cast[key] = time
            if run.last then run.gap = math.sqrt(distance2(p,run.last)) end
            run.last = point(p)
        end
    end
    run.counts,run.cd = counts,cd
    return nextCast
end

local function word(value)
    local n = min(65535,max(0,floor(value+.5)))
    return floor(n/256),mod(n,256)
end

local function put(data,index,p,t)
    local x,y = vector(p,t)
    data[index],data[index+1] = word(x and 32768+4*x or 0)
    data[index+2],data[index+3] = word(y and 32768+4*y or 0)
end

local function update()
    local phase = AZS_GetPhase()
    if phase ~= "ready" and phase ~= "playing" then
        frame:Hide()
        return
    end
    local p, time = AZS_GetPlayerPosition(), AZS_GetRunTime()
    if not p or not p.runId or not p.x or not p.y or p.positionAvailable == false or not time then
        frame:Hide()
        return
    end
    if not run or not vector(p,run.origin) or time < run.time then
        run = {origin=point(p),counts={},cd={},cast={},total=0,serial=0,kind=0,kills=0}
    end
    run.time = time
    local target = targets(p)
    local first,second = chests(p)
    local cd = totems(p,time)
    local cleared = 0
    for _,boss in ipairs(AZS_SCHEDULE or {}) do
        if boss.state ~= "dead" then break end
        cleared = cleared + 1
    end
    local data = {165,196,zones[(AZS_ZONE or {}).zone] or 0,run.kind,
                  run.serial,byte(run.kills),min(5,cleared)}
    put(data,8,p,target)
    put(data,12,p,first)
    put(data,16,run.origin,p)
    data[20],data[21] = word(run.total)
    data[22] = run.gap and min(254,byte(4*run.gap)) or 255
    local dx,dy = vector(p,run.last)
    data[23],data[24],data[25] = dx and byte(128+4*dx) or 0,dy and byte(128+4*dy) or 0,cd
    data[26],data[27] = word(first and first.id or 0)
    dx,dy = vector(p,second)
    data[28],data[29] = dx and max(1,byte(128+dx)) or 0,dy and max(1,byte(128+dy)) or 0
    data[30] = mod(floor(time*10),256)
    draw(data)
    frame:Show()
end

driver:SetScript("OnUpdate",function()
    if not AZS_GetPhase or not AZS_GetWorldAnchors or not AZS_GetPlayerPosition
       or not AZS_GetRunTime then return end
    local now = GetTime()
    if lastUpdate and now-lastUpdate < .1 then return end
    lastUpdate = now
    update()
end)
