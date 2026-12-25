"""Writes the invented pages of this bench. Every name, place and figure is made up.

``data-gold`` marks what a person would call the page itself; ``data-gold="no"`` takes a piece out again.
The scorer takes the marks off before the page is read, so the reader never sees them.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
LOREM = {
    1: "The council voted on Tuesday to open the river road to cyclists every weekend from March, after a trial that ran for eleven weeks and counted 48,200 riders.",
    2: "Shop owners along the road were split. Some said sales of drinks went up by a third, while two garages said customers could not reach them before noon.",
    3: "A report on traffic in the side streets is due in May. Until then buses keep their normal route and the ferry runs every twenty minutes.",
}
MENU = '<ul class="nav-list">' + "".join(f'<li><a href="/{w.lower()}">{w}</a></li>' for w in ("Home", "News", "Sport", "Money", "Weather", "Travel", "Food", "Jobs", "Contact")) + "</ul>"
FOOT = '<footer><p>Copyright 2026 Example Media. All rights reserved. Reproduction needs written permission.</p><ul><li><a href="/t">Terms</a></li><li><a href="/p">Privacy</a></li></ul></footer>'

PAGES: dict[str, str | bytes] = {}

# -- dev: looked at while the rules were made --------------------------------------------------

PAGES["dev/news_article"] = f"""<!doctype html><html lang="en"><head><title>River road opens to cyclists - The Example Post</title><meta property="article:published_time" content="2026-11-04T08:00:00Z"></head><body>
<header class="site-header"><a href="/">The Example Post</a><nav>{MENU}</nav></header>
<div class="cookie-banner"><p>We use cookies to improve your visit. By going on you agree to our use of cookies.</p><button>Accept</button></div>
<main><article data-gold><h1>River road opens to cyclists</h1><p class="byline">By Mira Tanaka, 4 November 2026</p><p>{LOREM[1]}</p>
<div class="ad-slot" data-gold="no"><p>Advertisement. Buy one tyre and get the second for half the price today only.</p></div><p>{LOREM[2]}</p>
<h2>What happens next</h2><p>{LOREM[3]}</p></article>
<aside data-gold="no"><h3>Most read</h3><ul><li><a href="/1">Ferry prices to rise in June</a></li><li><a href="/2">New bakery wins prize</a></li><li><a href="/3">Snow on the pass</a></li></ul></aside></main>{FOOT}</body></html>"""

PAGES["dev/shop_product"] = """<!doctype html><html><head><title>Oak desk 120 cm | Example Home</title><script type="application/ld+json">{"@type":"Product","name":"Oak desk 120 cm","sku":"OD-120","offers":{"@type":"Offer","price":"349.00","priceCurrency":"SGD","availability":"https://schema.org/InStock"}}</script></head><body>
<div id="topbar"><a href="/cart">Cart (0)</a> <a href="/login">Sign in</a></div><div class="breadcrumbs"><a href="/">Home</a> / <a href="/desks">Desks</a></div>
<div class="product" data-gold><h1>Oak desk 120 cm</h1><div class="price"><del>S$ 429.00</del> <span class="cur">S$</span><span class="amt">349.00</span></div><p>Solid oak top, 28 mm thick, with a cable hole on the left. Comes in two boxes and takes about forty minutes to build.</p>
<table><tr><th>Width</th><td>120 cm</td></tr><tr><th>Depth</th><td>60 cm</td></tr><tr><th>Weight</th><td>31 kg</td></tr></table>
<ul class="points"><li>Ships in 3 to 5 days</li><li>Two year guarantee</li></ul></div>
<div class="share-buttons"><a href="#">Share on one site</a><a href="#">Share on another site</a></div>
<div class="related-products"><h3>You may also like</h3><div><a href="/x">Walnut shelf</a> S$ 99</div><div><a href="/y">Desk lamp</a> S$ 45</div></div></body></html>"""

PAGES["dev/data_table"] = """<html><body><div class="header">Example Statistics Office</div><div id="content" data-gold><h1>Visitors by quarter</h1><p>Figures are arrivals by air, sea and land. The last quarter is an early count.</p>
<table><caption>Arrivals, thousands</caption><thead><tr><th>Quarter</th><th>Air</th><th>Sea</th><th>Land</th></tr></thead><tbody><tr><td>2026 Q1</td><td>1,204</td><td>88</td><td>430</td></tr><tr><td>2026 Q2</td><td>1,167</td><td>91</td><td>455</td></tr><tr><td>2026 Q3</td><td>1,390</td><td>102</td><td>471</td></tr></tbody></table><p class="note">Source: border counts. Rounded to the nearest thousand.</p></div><div class="footer">Contact the office for more tables.</div></body></html>"""

PAGES["dev/forum_thread"] = """<html><head><title>Pump makes a grinding noise - Example Pond Forum</title></head><body><div class="menu"><a href="/">Forum home</a> <a href="/new">New posts</a> <a href="/search">Search</a></div>
<div class="thread" data-gold><h1>Pump makes a grinding noise</h1>
<div class="post"><div class="user">pondking</div><div class="when">3 Oct 2026, 19:20</div><div class="body">My 4000 litre pump started to grind after the storm. It still moves water but the noise wakes the neighbours. Do I have to buy a new one?</div><div class="signature" data-gold="no">Fish keeper since 1998. Ask me about koi.</div></div>
<div class="post"><div class="user">marsh_ella</div><div class="when">3 Oct 2026, 20:05</div><div class="body">Open the front and look at the impeller. Mine had a small stone in it. Took ten minutes to clean and it has been quiet since.</div></div>
<div class="post"><div class="user">pondking</div><div class="when">4 Oct 2026, 08:11</div><div class="body">It was a snail shell. Fixed, thank you!</div></div></div>
<div class="pagination"><a href="?p=1">1</a> <a href="?p=2">2</a> <a href="?p=3">Next</a></div><div class="footer">Powered by an example board</div></body></html>"""

PAGES["dev/docs_page"] = """<!doctype html><html><head><title>Upload a file - Example API</title></head><body><nav class="side"><ul><li><a href="/start">Getting started</a></li><li><a href="/auth">Sign requests</a></li><li><a href="/upload">Upload a file</a></li><li><a href="/errors">Errors</a></li></ul></nav>
<main data-gold><h1>Upload a file</h1><p>Send the file as the body of a <code>PUT</code> request. A file can be up to 5 GB.</p><h2>Request</h2><pre><code>curl -X PUT https://api.example.com/v2/files/report.pdf \\
  -H "Authorization: Bearer $KEY" \\
  --data-binary @report.pdf</code></pre><h2>Answers</h2><table><tr><th>Code</th><th>Meaning</th></tr><tr><td>201</td><td>The file was stored</td></tr><tr><td>413</td><td>The file is too large</td></tr></table><h3>Limits</h3><ol><li>Ten uploads at once</li><li>One name for each file</li></ol></main></body></html>"""

PAGES["dev/messy_old"] = """<HTML><HEAD><TITLE>Example Motor Spares<BODY bgcolor=#ffffff><CENTER><TABLE width=700><TR><TD width=150 valign=top><FONT size=1><A HREF=index.htm>Home</A><BR><A HREF=parts.htm>Parts</A><BR><A HREF=map.htm>Map</A><BR><A HREF=mail.htm>Write</A></FONT>
<TD valign=top><DIV data-gold><FONT size=5><B>Spare parts for small boats</B></FONT><P>We keep parts for engines from 2 to 60 horse power<P>Open every day but Friday<BR>Phone before you come<P><B>This month</B>
<TABLE border=1><TR><TD>Part<TD>Price<TR><TD>Impeller kit<TD>RM 48<TR><TD>Fuel filter<TD>RM 22.50<TR><TD>Propeller, 9 inch<TD>RM 310</TABLE><P>Prices do not include post &amp; packing</DIV></TABLE></CENTER><HR><FONT size=1>Last changed in 2009. Best seen at 800 x 600</FONT>"""

# -- heldout: written after the rules, scored once before anything was changed -----------------

PAGES["heldout/news_div_soup"] = f"""<!doctype html><html><head><title>Harbour crane returns to work | Example Coast News</title></head><body><div class="w1"><div class="a7"><div><a href="/">Example Coast News</a></div><div>{MENU}</div></div>
<div class="b2"><div class="c9" data-gold><div class="h-big"><h1>Harbour crane returns to work</h1></div><div class="k">Updated 9 December 2026, 14:10</div><div class="t">The tallest crane in the harbour lifted its first container on Monday, nine months after a storm bent its arm.</div>
<div class="t">Engineers replaced 62 metres of steel and tested it with a load of 48 tonnes. The work cost 3.6 million, a tenth less than planned.</div><div class="q">"We slept badly for weeks," said the harbour master, Idris Vale. "Now it is quiet again."</div><div class="t">Two smaller cranes will be repaired in spring. Ships that waited outside the port can come in from Thursday.</div></div>
<div class="d4"><div><a href="/n1">Fish market moves indoors for winter</a></div><div><a href="/n2">School band looks for a drummer</a></div><div><a href="/n3">Lighthouse tours sold out</a></div><div><a href="/n4">Letters to the editor</a></div></div></div>
<div class="z1">Example Coast News is made by a small team. Write to us with a story.</div></div></body></html>"""

PAGES["heldout/shop_listing"] = """<!doctype html><html><head><title>Kettles - Example Kitchen</title></head><body><header><nav><a href="/">Home</a><a href="/pans">Pans</a><a href="/kettles">Kettles</a><a href="/sale">Sale</a></nav></header>
<main><div data-gold><h1>Kettles</h1><p>14 results</p></div><aside class="filters"><h4>Filter</h4><ul><li><a href="?c=red">Red</a></li><li><a href="?c=blue">Blue</a></li></ul></aside><ul class="grid" data-gold>
<li><a href="/k1"><img src="k1.jpg" alt="Picture of a kettle"><h2>Steel kettle 1.7 L</h2></a><p class="price">RM 119.00</p><p>In stock</p></li>
<li><a href="/k2"><img src="k2.jpg"><h2>Glass kettle 1.5 L</h2></a><p class="price">RM 149.00</p><p>In stock</p></li>
<li><a href="/k3"><img src="k3.jpg"><h2>Travel kettle 0.5 L</h2></a><p class="price">RM 79.90</p><p>Sold out</p></li></ul></main>
<div class="newsletter-box"><h3>Join our letter</h3><p>Get ten percent off your first order when you join.</p><form><input type="email"><button>Join</button></form></div></body></html>"""

PAGES["heldout/table_spans"] = """<html><head><title>Ferry times and fares</title></head><body><h1 data-gold>Ferry times and fares</h1><div class="lang"><a href="/en">English</a> <a href="/ms">Melayu</a></div><p data-gold>Times are for the dry season. In the wet season the last boat leaves an hour earlier.</p>
<table data-gold><tr><th rowspan="2">Route</th><th colspan="2">Fare</th><th rowspan="2">First boat</th></tr><tr><th>Adult</th><th>Child</th></tr><tr><td>Pier to North Isle</td><td>RM 18</td><td>RM 9</td><td>07:15</td></tr><tr><td>Pier to South Isle</td><td>RM 24</td><td>RM 12</td><td>08:00</td></tr><tr><td>North Isle to South Isle</td><td colspan="2">RM 10 for everybody</td><td>10:30</td></tr></table>
<p data-gold>Bicycles travel free outside school holidays.</p><div id="footer">Example Ferries. Seats cannot be kept.</div></body></html>"""

PAGES["heldout/question_site"] = """<!doctype html><html><head><title>How do I stop bread sticking to the tin? - Example Kitchen Questions</title></head><body><header><a href="/">Example Kitchen Questions</a><form role="search"><input></form></header>
<div class="container"><div id="question-header" data-gold><h1>How do I stop bread sticking to the tin?</h1></div><div id="mainbar"><div class="question" data-gold><div class="vote">14</div><div class="post-text"><p>I use a steel tin and butter it, but the bottom always tears. The dough is 75% water.</p></div><div class="tags" data-gold="no"><a href="/t/bread">bread</a> <a href="/t/tins">tins</a></div></div>
<div class="answer" data-gold><div class="vote">31</div><div class="post-text"><p>Butter holds water, and water makes glue with flour. Use <strong>solid fat</strong> or oil, then dust with rice flour.</p><blockquote><p>Rice flour has no gluten, so it does not stick.</p></blockquote><p>Let the loaf stand for five minutes before you turn it out.</p></div><div class="who">answered by crumb_dev, 12 May 2026</div></div>
<div class="answer" data-gold><div class="vote">6</div><div class="post-text"><p>Line the tin with paper. It is not elegant but it never fails.</p></div></div></div>
<div id="sidebar" class="sidebar"><h4>Related</h4><ul><li><a href="/q/2">Why is my crust soft?</a></li><li><a href="/q/3">Can I freeze dough?</a></li></ul></div></div><footer>Site design by nobody</footer></body></html>"""

PAGES["heldout/docs_reference"] = """<!doctype html><html><head><title>resize() - Example Image Library 4.2 documentation</title></head><body><div class="related" role="navigation"><ul><li><a href="genindex.html">index</a></li><li><a href="next.html">next</a></li></ul></div>
<div class="document"><div class="body" role="main" data-gold><h1>resize()</h1><p><code>resize(image, width, height=None, *, keep=True)</code></p><p>Gives back a new image. The one you pass in is not changed.</p><dl><dt>width</dt><dd>The new width in pixels. Must be more than 0.</dd><dt>height</dt><dd>The new height. Left out, it follows the width.</dd><dt>keep</dt><dd>Keep the shape of the picture. On by default.</dd></dl>
<div class="admonition note"><p>Note</p><p>Before version 4.0 the function changed the image itself.</p></div><h2>Example</h2><pre>small = resize(photo, 320)
print(small.size)
# (320, 213)</pre></div></div><div class="sphinxsidebar" role="navigation"><h3>Contents</h3><ul><li><a href="#a">resize()</a></li><li><a href="#b">Example</a></li></ul></div></body></html>"""

PAGES["heldout/wiki_page"] = """<!doctype html><html lang="en"><head><title>Lake Orvane - Example Encyclopedia</title></head><body><div id="mw-panel"><ul><li><a href="/m">Main page</a></li><li><a href="/r">Random page</a></li></ul></div><div id="content" data-gold><h1>Lake Orvane</h1><div class="hatnote" data-gold="no"></div>
<table class="infobox"><tr><th colspan="2">Lake Orvane</th></tr><tr><th>Area</th><td>41.8 km2</td></tr><tr><th>Deepest point</th><td>96 m</td></tr><tr><th>Islands</th><td>7</td></tr></table>
<p><b>Lake Orvane</b> is a freshwater lake in the made-up district of Halden. It lies 312 m above the sea.<sup><a href="#1">[1]</a></sup> The lake froze over in 1963 and again in 1987.<sup><a href="#2">[2]</a></sup></p><div id="toc" class="toc" data-gold="no"><h2>Contents</h2><ul><li><a href="#h">History</a></li><li><a href="#w">Wildlife</a></li></ul></div>
<h2>History</h2><p>A stone pier from the ninth century was found in 1931 by a farmer looking for a lost cow. The pier is 14 m long.</p><h2>Wildlife</h2><ul><li>Pike and perch</li><li>Black-throated diver, about 20 pairs</li><li>Otter, seen again since 2004</li></ul></div>
<div id="footer"><ul><li>This page was last changed on 2 June 2026.</li></ul></div></body></html>"""

PAGES["heldout/messy_unclosed"] = """<html><head><title>COMMUNITY NOTICE<title></head><body><div class=top><a href=/>home<a href=/news>news<a href=/contact>contact</div><div data-gold><h2>Water will be off on Saturday</h3><p>The water in streets 4 to 9 is off on <b>Saturday 14 March<b> from 9 am to 3 pm.<p>Fill a bucket the night before<ul><li>Streets 4, 5 and 6: off from 9 am<li>Streets 7 to 9: off from 11 am</ul><p>A truck with drinking water stands at the school gate</p></p></div><script>var a = "<div>not text</div>";</script><div class="side bar sidebar"><p>Lost: one grey cat. Found: two umbrellas</div><!-- old notice: water off in January --><p style="display:none">hidden words that nobody sees</p></body>"""

PAGES["heldout/chinese_news"] = ("<html><head><meta http-equiv=\"Content-Type\" content=\"text/html; charset=gb2312\"><title>\u6e2f\u53e3\u65b0\u7801\u5934\u5f00\u653e_\u793a\u4f8b\u65b0\u95fb\u7f51</title></head><body><div class=\"nav\"><a href=\"/\">\u9996\u9875</a><a href=\"/a\">\u56fd\u5185</a><a href=\"/b\">\u56fd\u9645</a></div>"
    "<div class=\"article\" data-gold><h1>\u6e2f\u53e3\u65b0\u7801\u5934\u5f00\u653e</h1><p class=\"time\">2026\u5e7411\u67082\u65e5</p><p>\u65b0\u7801\u5934\u5468\u4e00\u6b63\u5f0f\u5f00\u653e\uff0c\u6bcf\u5929\u53ef\u4ee5\u505c\u9760\u5341\u516d\u8258\u8d27\u8239\u3002</p><p>\u5de5\u7a0b\u7528\u4e86\u4e09\u5e74\uff0c\u603b\u6295\u8d448.6\u4ebf\u5143\u3002\u8d1f\u8d23\u4eba\u8bf4\uff0c\u660e\u5e74\u8fd8\u4f1a\u5efa\u7b2c\u4e8c\u671f\u3002</p></div>"
    "<div class=\"footer\">\u7248\u6743\u6240\u6709 \u793a\u4f8b\u65b0\u95fb\u7f51</div></body></html>").encode("gb18030")

PAGES["heldout/malay_notice"] = """<html><head><meta charset="windows-1252"><title>Notis penutupan jalan</title></head><body><table width="100%"><tr><td class="menu"><a href="/">Utama</a> | <a href="/borang">Borang</a> | <a href="/aduan">Aduan</a></td></tr><tr><td><div data-gold><h1>Notis penutupan jalan</h1><p>Jalan Contoh 3 ditutup mulai 8 Januari 2027 hingga 22 Januari 2027 untuk kerja paip.</p><p>Penduduk boleh guna Jalan Contoh 5. Bas sekolah tetap berhenti di tempat yang sama \u2013 tiada perubahan waktu.</p><p>Had laju di lencongan ialah 30 km/j.</p></div></td></tr></table></body></html>""".encode("cp1252")

PAGES["heldout/restaurant_menu"] = """<!doctype html><html><head><title>Menu - The Example Table</title></head><body><nav class="navbar"><a href="/">Start</a><a href="/menu">Menu</a><a href="/book">Book</a></nav><section class="menu" data-gold><h1>Menu</h1><div class="menu-section"><h2>Starters</h2><div class="menu-item"><span class="name">Pumpkin soup</span><span class="price">14</span><p>With toasted seeds and sour cream</p></div><div class="menu-item"><span class="name">Smoked trout</span><span class="price">22</span><p>Rye bread, pickled cucumber</p></div></div><div class="menu-section"><h2>Mains</h2><div class="menu-item"><span class="name">Lentil pie</span><span class="price">28</span><p>Slow cooked, with a potato crust</p></div></div><p>Prices in ringgit, tax included.</p></section><div class="social"><a href="#">Follow us</a></div></body></html>"""

PAGES["heldout/faq_details"] = """<!doctype html><html><head><title>Delivery questions</title></head><body><header class="masthead"><a href="/">Example Parcel</a></header><main data-gold><h1>Delivery questions</h1><details><summary>How long does it take?</summary><p>Two working days in town, four elsewhere. Islands take up to nine.</p></details><details><summary>What if nobody is home?</summary><p>The driver tries again the next day, then leaves the parcel at the nearest shop for 7 days.</p></details><details><summary>Can I change the address?</summary><p>Yes, until the parcel is on the van. It costs 3.50.</p></details></main><div class="chat-widget livechat">Hi! Need help? Chat with us now</div></body></html>"""

PAGES["heldout/press_breaks"] = """<html><head><title>Example Foods opens second bakery</title></head><body><div id="nav"><a href="/">Company</a> <a href="/press">Press</a> <a href="/jobs">Jobs</a></div><div id="text" data-gold><b>Example Foods opens second bakery</b><br><br>Example Foods will open a bakery in the east of the city on 1 February 2027. It will employ 85 people and bake 40,000 loaves a day.<br><br>The building was a cinema until 2011. The company kept the old front and the ticket window, where visitors can buy bread.<br><br>About Example Foods<br>Example Foods was started in 1974 by two sisters. It now sells in 212 shops.</div><div id="share"><a href="#">Print</a> <a href="#">Mail</a></div></body></html>"""

PAGES["heldout/blog_modal"] = f"""<!doctype html><html><head><title>What I learned from a year without a car</title></head><body class="has-sidebar"><div class="modal-overlay"><div class="popup"><h2>Wait! Before you go</h2><p>Sign up and get our free guide to saving money on fuel and insurance.</p></div></div><div class="layout"><div class="post-content" data-gold><h1>What I learned from a year without a car</h1><p>I sold it in January 2026 for 9,400 and thought I would buy another by summer. I did not.</p><h2>The money</h2><p>Trains, two rented vans and one very long taxi came to 2,310 for the year. Parking alone used to be more.</p><figure><img src="b.jpg" alt="A red bicycle"><figcaption>The bicycle that did most of the work</figcaption></figure><h2>The rain</h2><p>Buy good trousers. Nothing else you read about cycling matters as much.</p></div><div class="widget-area sidebar"><h3>About me</h3><p>I write about small changes and big shoes.</p><h3>Archive</h3><ul><li><a href="/2025">2025</a></li><li><a href="/2024">2024</a></li></ul></div></div><div class="related-posts"><h3>Read next</h3><p><a href="/z">How to pack light</a></p></div>{FOOT}</body></html>"""

PAGES["heldout/job_list"] = """<!doctype html><html><head><title>Open jobs</title></head><body><div class="page"><div class="header-wrap"><ul class="tabs"><li><a href="/">About</a></li><li><a href="/team">Team</a></li><li><a href="/jobs">Jobs</a></li></ul></div><div class="content" data-gold><h1>Open jobs</h1><div class="job"><h3><a href="/j/1">Night baker</a></h3><p>East bakery, full time. From 3,900 a month.</p></div><div class="job"><h3><a href="/j/2">Van driver</a></h3><p>Two routes, six days. A clean licence is needed.</p></div><div class="job"><h3><a href="/j/3">Bookkeeper</a></h3><p>Part time, three mornings a week.</p></div></div><div class="bottom footer-links"><a href="/imprint">Imprint</a></div></div></body></html>"""

# -- fresh: written after the rules were changed for what ``heldout`` showed, scored once -------

PAGES["fresh/header_article"] = """<!doctype html><html><head><title>A bridge of glass | Example Weekly</title></head><body><header class="top"><div class="brand"><a href="/">Example Weekly</a></div><ul><li><a href="/culture">Culture</a></li><li><a href="/science">Science</a></li></ul></header><article data-gold><header><h1>A bridge of glass</h1><p>Walkers can see the gorge 90 metres below their shoes</p><time datetime="2026-08-19">19 August 2026</time></header><section><p>The bridge at Tarn Gorge opened to walkers on Sunday. It is 214 metres long and can carry 300 people at a time.</p><p>Each pane weighs 500 kilograms. A crew will change two of them every month, so that none is older than ten years.</p></section><footer data-gold="no"><a href="/tag/bridges">bridges</a> <a href="/tag/glass">glass</a></footer></article><section id="comments" class="comments"><h3>3 comments</h3><p>I would never walk on that.</p><p>Been there, it is lovely.</p></section></body></html>"""

PAGES["fresh/gov_layout_tables"] = """<html><head><title>Fees for a market stall</title></head><body><table width="980" cellpadding="0"><tr><td colspan="2"><img src="crest.gif" alt="crest"></td></tr><tr><td width="180" valign="top"><table><tr><td><a href="a.asp">Permits</a></td></tr><tr><td><a href="b.asp">Waste</a></td></tr><tr><td><a href="c.asp">Parks</a></td></tr></table></td><td valign="top"><div data-gold><p><b>Fees for a market stall</b></p><p>A stall needs a permit. Hand in the form at least 14 days before the first market day.</p><table border="1"><tr><td><b>Stall</b></td><td><b>Per day</b></td><td><b>Per year</b></td></tr><tr><td>Up to 3 m</td><td>12.00</td><td>480.00</td></tr><tr><td>3 m to 6 m</td><td>20.00</td><td>800.00</td></tr></table><p>Food stalls pay 5.00 more a day for cleaning.</p></div></td></tr></table></body></html>"""

PAGES["fresh/shop_accordion"] = """<!doctype html><html><head><title>Rain jacket Tern - Example Outdoor</title></head><body><div class="promo-bar">Free post over 80 this week only</div><nav class="mega-menu"><a href="/men">Men</a><a href="/women">Women</a><a href="/kids">Kids</a></nav><div class="pdp" data-gold><h1>Rain jacket Tern</h1><span class="sku">Item 77-204</span><div class="price-box"><span>EUR</span> <span>129.95</span></div><p>Three layers, sealed seams and a hood that fits over a helmet.</p><div class="acc"><h3>Material</h3><p>Outside 100% nylon, made from old fishing nets.</p></div><div class="acc"><h3>Care</h3><p>Wash at 30 degrees. No softener.</p></div><div class="sizes"><table><tr><th>Size</th><th>Chest</th></tr><tr><td>S</td><td>90 to 96 cm</td></tr><tr><td>M</td><td>97 to 103 cm</td></tr></table></div></div><div class="recommendations"><h2>Goes well with</h2><ul><li><a href="/p/1">Wool hat</a></li><li><a href="/p/2">Dry bag</a></li></ul></div></body></html>"""

PAGES["fresh/home_with_teasers"] = """<!doctype html><html><head><title>Example Valley Times</title></head><body><div class="menu-bar"><a href="/">Front</a><a href="/local">Local</a><a href="/sport">Sport</a></div><main data-gold><h1>Today in the valley</h1><article><h2><a href="/a">Snow closes the upper road</a></h2><p>The road above Kestrel Farm is shut until Thursday. Milk is fetched by tractor.</p></article><article><h2><a href="/b">Choir turns one hundred</a></h2><p>Forty singers and one very old piano. The concert on Saturday is free.</p></article><article><h2><a href="/c">Goalkeeper signs for two years</a></h2><p>She turned down a bigger club to stay near her horses.</p></article></main><div class="advertisement"><p>Tyres, tyres, tyres. Call now.</p></div></body></html>"""

PAGES["fresh/spec_sheet"] = """<html><head><title>HX-200 pump data</title></head><body><div class="topnav"><a href="/">Products</a><a href="/dealers">Dealers</a></div><div class="main" data-gold><h1>HX-200 pump</h1><h2>Data</h2><dl><div><dt>Flow</dt><dd>200 l/min</dd></div><div><dt>Lift</dt><dd>32 m</dd></div><div><dt>Power</dt><dd>1.5 kW, 230 V</dd></div></dl><h2>In the box</h2><ul><li>Pump</li><li>Hose clamps<ul><li>two of 32 mm</li><li>two of 25 mm</li></ul></li><li>Handbook</li></ul><p>Do not run it dry for more than 30 seconds.</p></div></body></html>"""

PAGES["fresh/minutes_page"] = """<!doctype html><html><head><title>Minutes of 12 May 2026</title></head><body><div id="skip"><a href="#c">Skip to content</a></div><div class="site-nav"><ul><li><a href="/about">About us</a></li><li><a href="/minutes">Minutes</a></li><li><a href="/join">Join</a></li></ul></div><div id="c" data-gold><h1>Minutes of 12 May 2026</h1><p><strong>There:</strong> nine members, two guests.</p><ol><li>The shed roof leaks. Oskar gets three offers by June.</li><li>Entry fees stay at 15 for adults and 6 for children.</li><li>The summer party is on 11 July.</li></ol><p>Next meeting: 9 June, 19:30, in the reading room.</p></div><div class="sidebar-right"><h3>Dates</h3><p>Open day in September</p></div></body></html>"""

PAGES["fresh/japanese_shop"] = "<html><head><meta charset=\"shift_jis\"><title>\u6728\u306e\u6905\u5b50</title></head><body><div class=\"gnav\"><a href=\"/\">\u30db\u30fc\u30e0</a><a href=\"/c\">\u30ab\u30fc\u30c8</a></div><div class=\"item\" data-gold><h1>\u6728\u306e\u6905\u5b50</h1><p>\u5317\u306e\u68ee\u306e\u6728\u3067\u4f5c\u308a\u307e\u3057\u305f\u3002\u9ad8\u3055\u306f42\u30bb\u30f3\u30c1\u3067\u3059\u3002</p><p>\u4fa1\u683c 12,800\u5186</p></div></body></html>".encode("cp932")

PAGES["fresh/twice_drawn"] = """<!doctype html><html><head><title>Tide table for Monday</title></head><body><div class="hidden" ><p>Old times: 04:10 and 16:40</p></div><section data-gold><h1>Tide table for Monday</h1><p>High water in the harbour comes twenty minutes later than at the pier, so add that to every time below.</p><table><tr><th>High</th><th>Low</th></tr><tr><td>05:12</td><td>11:20</td></tr><tr><td>17:38</td><td>23:49</td></tr></table></section><section class="only-phone" aria-hidden="true"><p>High water in the harbour comes twenty minutes later than at the pier, so add that to every time below.</p></section></body></html>"""


def main() -> None:
    for name, page in PAGES.items():
        path = HERE / f"{name}.html"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(page if isinstance(page, bytes) else page.encode("utf-8"))
    print(len(PAGES), "pages")


if __name__ == "__main__":
    main()
