import json
import pathlib
import urllib.request

dest = pathlib.Path.home() / "Área de trabalho/bots/Derisor/human_data/vouchers/img"
dest.mkdir(parents=True, exist_ok=True)

vouchers = json.loads("{\"Overstock\":\"https://balatrowiki.org/images/Overstock.png?b4989\",\"Overstock_Plus\":\"https://balatrowiki.org/images/Overstock_Plus.png?4a52d\",\"Clearance_Sale\":\"https://balatrowiki.org/images/Clearance_Sale.png?81b1b\",\"Liquidation\":\"https://balatrowiki.org/images/Liquidation.png?81b1b\",\"Hone\":\"https://balatrowiki.org/images/Hone.png?40dc6\",\"Glow_Up\":\"https://balatrowiki.org/images/Glow_Up.png?40dc6\",\"Reroll_Surplus\":\"https://balatrowiki.org/images/Reroll_Surplus.png?40dc6\",\"Reroll_Glut\":\"https://balatrowiki.org/images/Reroll_Glut.png?40dc6\",\"Crystal_Ball\":\"https://balatrowiki.org/images/Crystal_Ball.png?40dc6\",\"Omen_Globe\":\"https://balatrowiki.org/images/Omen_Globe.png?40dc6\",\"Telescope\":\"https://balatrowiki.org/images/Telescope.png?40dc6\",\"Observatory\":\"https://balatrowiki.org/images/Observatory.png?40dc6\",\"Grabber\":\"https://balatrowiki.org/images/Grabber.png?40dc6\",\"Nacho_Tong\":\"https://balatrowiki.org/images/Nacho_Tong.png?ff88b\",\"Wasteful\":\"https://balatrowiki.org/images/Wasteful.png?40dc6\",\"Recyclomancy\":\"https://balatrowiki.org/images/Recyclomancy.png?40dc6\",\"Tarot_Merchant\":\"https://balatrowiki.org/images/Tarot_Merchant.png?40dc6\",\"Tarot_Tycoon\":\"https://balatrowiki.org/images/Tarot_Tycoon.png?40dc6\",\"Planet_Merchant\":\"https://balatrowiki.org/images/Planet_Merchant.png?40dc6\",\"Planet_Tycoon\":\"https://balatrowiki.org/images/Planet_Tycoon.png?40dc6\",\"Seed_Money\":\"https://balatrowiki.org/images/Seed_Money.png?40dc6\",\"Money_Tree\":\"https://balatrowiki.org/images/Money_Tree.png?40dc6\",\"Blank\":\"https://balatrowiki.org/images/Blank.png?40dc6\",\"Antimatter\":\"https://balatrowiki.org/images/Antimatter.png?40dc6\",\"Magic_Trick\":\"https://balatrowiki.org/images/Magic_Trick.png?40dc6\",\"Illusion\":\"https://balatrowiki.org/images/Illusion.png?40dc6\",\"Hieroglyph\":\"https://balatrowiki.org/images/Hieroglyph.png?40dc6\",\"Petroglyph\":\"https://balatrowiki.org/images/Petroglyph.png?40dc6\",\"Director's_Cut\":\"https://balatrowiki.org/images/Director%27s_Cut.png?40dc6\",\"Retcon\":\"https://balatrowiki.org/images/Retcon.png?40dc6\",\"Paint_Brush\":\"https://balatrowiki.org/images/Paint_Brush.png?40dc6\",\"Palette\":\"https://balatrowiki.org/images/Palette.png?40dc6\"}")

for name, url in vouchers.items():
    filename = "".join(
        c if c not in '/\\:*?"<>|' else "_"
        for c in name
    ) + ".png"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            content = response.read()
        (dest / filename).write_bytes(content)
        print("OK:", filename)
    except Exception as e:
        print("ERRO:", name, e)

print("Finalizado!")
