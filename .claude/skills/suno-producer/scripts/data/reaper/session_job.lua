-- sp.py session-mix 用的 REAPER 脚本。session_fx.py 在最前面拼一行 local JOB = {...} 再交给 reaper.exe -new 跑。
-- 做的事：打开工程；按 JOB.set 用 ReaScript 设参数（只在直接写状态块不可靠时用）；按 JOB.vst3 加可选的 VST3；
-- 把每条轨、每个效果器的参数值和显示文字、包络点、发送、标记读出来写成 TSV；要保存就另存。不碰用户的工程和配置。
local R = reaper
local OUT = io.open(JOB.out, "wb")

local function clean(v)
  return (tostring(v):gsub("[\t\r\n]", " "))
end

local function w(...)
  local t = { ... }
  for i = 1, #t do t[i] = clean(t[i]) end
  OUT:write(table.concat(t, "\t") .. "\n")
end

local function num(v) return string.format("%.9g", v) end

-- VST3 没有公开的物理量换算：在 0..1 里二分，直到显示的数字最接近想要的值
local function set_by_text(tr, fx, name, want)
  local n = R.TrackFX_GetNumParams(tr, fx)
  for p = 0, n - 1 do
    local _, pn = R.TrackFX_GetParamName(tr, fx, p, "")
    if pn == name then
      local function shown(v)
        R.TrackFX_SetParamNormalized(tr, fx, p, v)
        local _, s = R.TrackFX_GetFormattedParamValue(tr, fx, p, "")
        return tonumber((s:gsub("[^%d%.%-]", ""))), s
      end
      local a, b = shown(0), shown(1)
      if not a or not b then return false, "显示的不是数字" end
      local up = b >= a
      local lo, hi = 0, 1
      for _ = 1, 40 do
        local mid = (lo + hi) / 2
        local v = shown(mid)
        if (v < want) == up then lo = mid else hi = mid end
      end
      local best, bv = lo, math.huge
      for _, c in ipairs({ lo, hi, 0, 1 }) do
        local v = shown(c)
        if math.abs(v - want) < bv then best, bv = c, math.abs(v - want) end
      end
      local v, s = shown(best)
      return true, s, v
    end
  end
  return false, "没有这个参数"
end

local function dump_env(kind, ti, env, extra)
  if not env then return end
  local n = R.CountEnvelopePoints(env)
  local br = {}
  for i = 0, n - 1 do
    local _, t, v, s = R.GetEnvelopePoint(env, i)
    br[#br + 1] = string.format("%.6f:%.9g:%d", t, v, s)
  end
  local _, chunk = R.GetEnvelopeStateChunk(env, "", false)
  w("ENV", ti, kind, extra or "", n, chunk:match("ACT (%d)") or "?", R.GetEnvelopeScalingMode(env), table.concat(br, " "))
end

local function dump()
  w("APP", R.GetAppVersion())
  w("PROJ", num(R.GetProjectTimeSignature2(0)), num(R.GetProjectLength(0)), num(R.GetSetProjectInfo(0, "PROJECT_SRATE", 0, false)))
  local i = 0
  while true do
    local ok, isr, pos, rend, name, idx = R.EnumProjectMarkers(i)
    if ok == 0 then break end
    w("MARK", isr and "R" or "M", num(pos), num(rend), name, idx)
    i = i + 1
  end
  for ti = 0, R.CountTracks(0) - 1 do
    local tr = R.GetTrack(0, ti)
    local _, name = R.GetTrackName(tr)
    w("TRACK", ti, name, R.GetTrackDepth(tr), R.GetMediaTrackInfo_Value(tr, "I_NCHAN"), num(R.GetMediaTrackInfo_Value(tr, "D_VOL")),
      num(R.GetMediaTrackInfo_Value(tr, "D_PAN")), R.GetMediaTrackInfo_Value(tr, "B_MUTE"), R.GetMediaTrackInfo_Value(tr, "B_PHASE"),
      R.CountTrackMediaItems(tr))
    for k = 0, R.CountTrackMediaItems(tr) - 1 do
      local it = R.GetTrackMediaItem(tr, k)
      local tk = R.GetActiveTake(it)
      local src = tk and R.GetMediaItemTake_Source(tk)
      w("ITEM", ti, num(R.GetMediaItemInfo_Value(it, "D_POSITION")), num(R.GetMediaItemInfo_Value(it, "D_LENGTH")),
        tk and num(R.GetMediaItemTakeInfo_Value(tk, "D_VOL")) or "?", src and num((R.GetMediaSourceLength(src))) or "0")
    end
    for s = 0, R.GetTrackNumSends(tr, -1) - 1 do
      local src = R.GetTrackSendInfo_Value(tr, -1, s, "P_SRCTRACK")
      local si = R.GetMediaTrackInfo_Value(src, "IP_TRACKNUMBER") - 1
      w("RECV", ti, si, num(R.GetTrackSendInfo_Value(tr, -1, s, "D_VOL")), R.GetTrackSendInfo_Value(tr, -1, s, "I_SENDMODE"),
        R.GetTrackSendInfo_Value(tr, -1, s, "I_DSTCHAN"), R.GetTrackSendInfo_Value(tr, -1, s, "B_PHASE"),
        R.GetTrackSendInfo_Value(tr, -1, s, "B_MUTE"))
      local e = R.GetTrackSendInfo_Value(tr, -1, s, "P_ENV:<VOLENV")
      if e and e ~= 0 and type(e) == "userdata" then dump_env("send", ti, e, si) end
    end
    for e = 0, R.CountTrackEnvelopes(tr) - 1 do
      local env = R.GetTrackEnvelope(tr, e)
      local _, en = R.GetEnvelopeName(env)
      dump_env("track", ti, env, en)
    end
    for fx = 0, R.TrackFX_GetCount(tr) - 1 do
      local _, fn = R.TrackFX_GetFXName(tr, fx, "")
      local np = R.TrackFX_GetNumParams(tr, fx)
      w("FX", ti, fx, fn, np, R.TrackFX_GetEnabled(tr, fx) and 1 or 0)
      for p = 0, np - 1 do
        local _, pn = R.TrackFX_GetParamName(tr, fx, p, "")
        local _, pv = R.TrackFX_GetFormattedParamValue(tr, fx, p, "")
        w("P", ti, fx, p, pn, pv, num((R.TrackFX_GetParam(tr, fx, p))))
      end
    end
  end
end

local ok, err = xpcall(function()
  if JOB.project then R.Main_openProject("noprompt:" .. JOB.project) end
  for _, s in ipairs(JOB.set or {}) do
    local tr = R.GetTrack(0, s.t)
    for _, c in ipairs(s.cfg or {}) do R.TrackFX_SetNamedConfigParm(tr, s.f, c[1], c[2]) end
    for _, p in ipairs(s.p or {}) do R.TrackFX_SetParam(tr, s.f, p[1], p[2]) end
  end
  for _, v in ipairs(JOB.vst3 or {}) do
    local tr = R.GetTrack(0, v.t)
    local at = R.TrackFX_AddByName(tr, v.name, false, -1000 - v.pos)
    w("VST3", v.t, v.pos, v.name, at)
    if at >= 0 then
      for _, p in ipairs(v.params or {}) do
        local good, s, val = set_by_text(tr, at, p[1], p[2])
        w("VST3P", v.t, v.pos, p[1], p[2], good and 1 or 0, s or "", val or "")
      end
    end
  end
  dump()
  if JOB.save then R.Main_SaveProjectEx(0, JOB.save, 0) end
end, debug.traceback)
OUT:close()
local m = io.open(JOB.marker, "wb")
m:write(ok and "OK" or ("FAIL " .. tostring(err)))
m:close()
-- 清掉“已改动”标记再退出，否则会弹“要不要保存”
R.GetSetProjectInfo(0, "DIRTY", 0, true)
R.Main_OnCommand(40004, 0)
