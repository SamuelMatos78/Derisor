"""Only already visible blind/tag UI metadata; no RNG or future blinds."""
import ctypes.util
from pathlib import Path
import unittest

from test_buyer_observation import run_lua


@unittest.skipUnless(ctypes.util.find_library('luajit-5.1'),'LuaJIT unavailable')
class SkipObservationTests(unittest.TestCase):
    def test_visible_ui_only_no_tag_creation_rng_or_hidden_boss_access(self):
        bridge=(Path(__file__).resolve().parents[1]/'bridge.lua').read_text().replace('return Bridge\n',
            'Bridge.test_skip=visible_skip_context\nBridge.test_encode=JSON.encode\nreturn Bridge\n')
        run_lua(self,'''local B=(function()\n'''+bridge+'''\nend)()
function pseudorandom(_) error('RNG must not be read') end
function Tag(_) error('extractor must not construct tags') end
function get_blind_amount(ante) assert(ante==1);return 300 end
local tag={key='tag_orbital',name='Orbital Tag',config={type='immediate',levels=3,seed='FORBIDDEN'},
 ability={orbital_hand='Pair'}}
local function box(proto,reward)
 return {get_UIE_by_ID=function(_,id)
  if id=='select_blind_button' then return {config={ref_table=proto}} end
  if id=='tag_container' and reward then return {config={ref_table=reward}} end
 end}
end
G={blind_select={},blind_select_opts={
 small=box({key='bl_small',name='Small Blind',mult=1,dollars=3},tag),
 big=box({key='bl_big',name='Big Blind',mult=1.5,dollars=4},nil)},
 GAME={blind_on_deck='Small',skips=2,hands_played=7,unused_discards=9,starting_params={ante_scaling=1},
 round_resets={ante=1,blind_states={Small='Select',Big='Upcoming'},blind_choices={Boss='HIDDEN'}},
 tags={{key='tag_double',name='Double Tag',config={type='tag_add'}}}}}
assert(B.test_skip('SHOP')==nil,'no menu-specific future blind leak in shops')
local s=B.test_skip('BLIND_SELECT')
assert(s.schema_version==1 and #s.blinds==2 and s.skips==2 and s.hands_played==7 and s.unused_discards==9)
assert(s.blinds[1].score==300 and s.blinds[2].score==450)
assert(s.blinds[1].tag.orbital_hand=='Pair' and s.blinds[1].tag.config.levels==3)
assert(#s.owned_tags==1 and s.owned_tags[1].key=='tag_double')
local text=B.test_encode(s)
assert(not text:find('FORBIDDEN') and not text:find('HIDDEN') and not text:find('seed'))
G.blind_select_opts.small=nil
assert(#B.test_skip('BLIND_SELECT').blinds==1,'an absent UI box is not reconstructed from private game data')
''')


if __name__=='__main__':unittest.main()
