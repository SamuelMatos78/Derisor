"""Public terminal outcome; never infer a win from an insufficient score."""
def run_outcome(game):
    if game.get('phase')=='MENU':return None
    if game.get('win_confirmed') is True:return 'win'
    # Old Lua exposed game.won, which vanilla sets before testing game_over
    # on the final boss. A fresh benchmark never continues into Endless.
    if game.get('phase')=='GAME_OVER':return 'loss'
    if game.get('win_confirmed') is False:return None
    return 'win' if game.get('run_outcome')=='win' else None
