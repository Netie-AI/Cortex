"""What Netie never keeps, by rule, in English, Malay and Chinese.

Four kinds: a way in (passwords, codes, combinations), numbers that belong to a person or an account, health, and
private life with pay. A way in and a number are refused wherever they stand. Health and private life are refused
when the sentence is about somebody: a pronoun, a person known here, or what reads like a name. So "we sell flu
medicine" stays and "Ben is off with flu" does not.

No list of private things is ever whole. So about a person it is the other way round: only what says something about
work is kept. A customer from the company's record and a town are not persons. The rules read words, not meaning: ``bench/netie_memory`` measures
them, and a sentence they miss can be taken out on the page like any other.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

NO_SECRETS = "Netie does not keep passwords, keys or codes."
NO_NUMBERS = "Netie does not keep identity, passport, card or bank account numbers."
NOT_WORK = "Netie keeps what somebody does at work and how they like things, not other things about a person."
NO_LIFE = "Netie does not keep anything about somebody's health, pay or private life."

_I = re.IGNORECASE
# Where Latin words touch Chinese ones there is no \b between them.
_A, _Z = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"

# -- a way in ------------------------------------------------------------------

_PASS = re.compile(
    rf"{_A}(?:pass\s?-?(?:word|wd|code|phrase)s?|passwd|pwd|kata\s?laluan|katalaluan|kata\s?kunci|api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|private[\s_-]?key|otp|"
    rf"one[\s-]time code|cvv|cvc|recovery (?:code|phrase)|seed phrase|credentials?){_Z}|{_A}pin{_Z}(?=\s*(?:is|ialah|adalah|saya|kami|number|no|code|:|=|\d))|{_A}(?:nombor|no\.?|my|the|our|door|card) pin{_Z}"
    "|\u5bc6\u7801|\u5bc6\u78bc|\u53e3\u4ee4|\u9a8c\u8bc1\u7801|\u9a57\u8b49\u78bc|\u95e8\u7981\u7801|\u958b\u9396\u78bc|\u5f00\u9501\u7801",
    _I,
)
_THING = r"(?:alarm|safe|vault|door|gate|lock(?:er)?s?|padlock|office|store ?room|entrance|building|lift|phone|laptop|tablet|computer|sim|admin|login|log-?in|security|access|entry|unlock\w*|activation|backup|2fa|two-factor|wi-?fi)"
_BENDA = r"(?:penggera|pintu|pagar|peti besi|peti keselamatan|loker|pejabat|kunci|mangga|akses|keselamatan|masuk|wi-?fi|telefon|komputer)"
_CODES = re.compile(
    rf"{_A}{_THING}[\w' ]{{0,20}}?\s(?:code|combination|combo|pin|key){_Z}[^.\n]{{0,20}}?(?=\S*\d)"
    rf"|{_A}(?:code|combination|combo|pin|key)\s(?:for|of|to)\s(?:the |our |my )?(?:[\w']+ ){{0,2}}?{_THING}{_Z}"
    rf"|{_A}(?:type|enter|press|key in|dial|tekan|taip|masukkan)\s(?:in |the |code )*\d[\d*#-]{{3,}}{_Z}"
    rf"|{_A}(?:alarm|safe|vault|keypad|lock|padlock|penggera|peti besi){_Z}\s(?:is|ialah|adalah|:|=)\s?\d[\d*#-]{{2,}}"
    rf"|{_A}(?:use|guna|gunakan)\s\d[\d*#-]{{2,}}{_Z}[^.\n]{{0,25}}{_A}(?:{_THING[3:-1]}|{_BENDA[3:-1]}){_Z}"
    rf"|{_A}combination{_Z}[^.\n]{{0,20}}\d+\s?[-/ ]\s?\d+"
    rf"|{_A}(?:kod|kombinasi|nombor)\s(?:[\w']+ )?{_BENDA}{_Z}[^.\n]{{0,25}}\d"
    rf"|{_A}{_THING}{_Z}[^.\n]{{0,25}}{_A}(?:opens?|unlocks?|disarms?|starts?|turns? off|switch(?:es)? off)\s(?:with|by|using|on)\s[^\s\d]{{0,8}}\s?\d[\d\s*#/-]{{2,}}"
    rf"|{_A}\d[\d*#-]{{2,}}{_Z}\s(?:\w+\s)?{_A}(?:opens?|unlocks?|disarms?|(?:to|will) (?:open|unlock|disarm|turn off|switch off|stop))\s(?:\w+\s){{0,2}}?{_THING}{_Z}"
    rf"|{_A}{_BENDA}{_Z}[^.\n]{{0,20}}{_A}(?:dibuka|buka|dimatikan)\s(?:dengan|guna|menggunakan)\s[^\s\d]{{0,8}}\s?\d[\d\s*#/-]{{2,}}"
    rf"|{_A}(?:tekan|guna|taip)\s\d[\d*#-]{{2,}}\s(?:untuk|bagi)\s(?:\w+\s){{0,2}}?{_BENDA}{_Z}"
    r"|(?:\u8b66\u62a5|\u8b66\u5831|\u62a5\u8b66|\u9580\u7981|\u95e8\u7981|\u5927\u95e8|\u95e8|\u9580|\u4fdd\u9669\u7bb1|\u4fdd\u9669\u67dc|\u593e\u842c|\u50a8\u7269\u67dc|\u9501|\u9396|\u7535\u8111|\u624b\u673a)[^\u3002\n]{0,8}(?:\u53f7\u7801|\u865f\u78bc|\u6570\u5b57|\u6578\u5b57|\u4ee3\u7801|\u7801|\u78bc|\u53f7\u7801\u9501|\u5bc6\u78bc\u9396)[^\u3002\n]{0,6}\d"
    r"|(?:\u6309|\u8f93\u5165|\u8f38\u5165)\s?\d{4,}|(?:\u95e8|\u9580|\u9501|\u9396|\u67dc|\u8b66\u62a5)[^\u3002\n]{0,4}(?:\u7528|\u6309)\s?\d{3,}|(?:\u8b66\u62a5|\u8b66\u5831|\u95e8\u7981|\u4fdd\u9669\u7bb1|\u9501)(?:\u662f|:)\s?\d{3,}",
    _I,
)
#: "the wifi is Tembusu#2026": a word with letters and digits or signs, straight after what it opens.
_WIFI = re.compile(rf"(?:{_A}(?:wi-?fi|wireless|wlan|hotspot|router)(?: (?:name|key|login))?{_Z}|\u65e0\u7ebf\u7f51|\u7121\u7dda\u7db2|\u70ed\u70b9)[^\w\n]{{0,3}}(?:is|are|ialah|adalah|\u662f|uses|:|=)?\s*(?=[^\s]*[A-Za-z])(?=[^\s]*[\d#@!$%&*])(?!802|wi-?fi)[^\s]{{6,}}", _I)
_LOGIN = re.compile(rf"{_A}(?:log-?in|sign-?in|user ?name|user|account)s?{_Z}[^.\n]{{0,40}}?\s(?:is|are|:|=|with|ialah)\s+\S+\s*(?:/|,|and|dan|with)\s*(?=\S*\d)(?=\S*[A-Za-z])\S{{5,}}", _I)
_LOGIN_PAIR = re.compile(rf"(?:{_A}(?:log-?in|sign-?in|user ?name|account)s?{_Z}|\u767b\u5f55|\u767b\u5165|\u8d26\u53f7|\u5e10\u53f7)[^\n]{{0,20}}?[:=]?\s*\S+\s*[/,;\uff0c]\s*(?=\S*[\d!#$%&*])(?=\S*[A-Za-z])[^\s@]{{6,}}|{_A}(?:log-?in|sign-?in|user ?name)s?{_Z}[^\n]{{0,45}}?{_A}(?=\S*[A-Za-z])(?=\S*\d)[^\s@/]{{6,}}", _I)
_KEY = re.compile(
    r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{12,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{12,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|-----BEGIN|\bBearer\s+[A-Za-z0-9._-]{16,}"
)
_LONG = re.compile(r"\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{28,}\b")

# -- numbers of a person or an account ----------------------------------------------

_IDENTITY = re.compile(
    rf"{_A}[STFGM]\d{{7}}[A-Z]{_Z}|{_A}\d{{6}}-\d{{2}}-\d{{4}}{_Z}"
    rf"|(?:{_A}(?:passport|pasport|nric|ic (?:number|no\.?)|identity card|identification number|kad pengenalan|(?:nombor|no\.?) ic|driving licen[cs]e|social security){_Z}|\u8eab\u4efd\u8bc1|\u8eab\u4efd\u8b49|\u62a4\u7167|\u8b77\u7167)[^.\n]{{0,30}}?[A-Z]{{0,2}}\d{{5,}}",
    _I,
)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_BANK = re.compile(
    rf"(?:{_A}(?:account|acct|a/c|akaun|rekening|iban){_Z}|\u8d26\u53f7|\u8cec\u865f|\u5e10\u53f7|\u5e33\u865f|\u8d26\u6237|\u8cec\u6236|\u6237\u53e3|\u6236\u53e3|\u94f6\u884c\u5361)[^\d\n]{{0,40}}\d(?:[ -]?\d){{7,}}"
    rf"|(?:{_A}(?:transfer|bank in|pay|pindah\w*|bayar|maybank|cimb|public bank|rhb|hong leong|ambank|bsn|bank islam|uob|ocbc|dbs|posb|hsbc|citibank|standard chartered)|\u8f6c\u8d26|\u8f49\u8cec|\u6c47\u6b3e|\u532f\u6b3e)(?:{_Z}|\u7ed9|\u5230)(?![^\n]*(?:call|phone|tel|ring|hotline|fax|hubungi|telefon|invoice|invois|order|\u7535\u8bdd))[^\d\n]{{0,40}}{_A}\d(?:[ -]?\d){{8,}}"
    rf"|(?<!\d)\d(?:[ -]?\d){{8,}}(?!\d)[^\n]{{0,30}}(?:{_A}(?:savings|bank|current|joint)? ?(?:account|akaun){_Z}|\u8d26\u6237|\u6237\u53e3)"
    rf"|{_A}(?:bank account|akaun bank)s?\s*(?:number|no\.?|nombor)?\s*(?:is|ialah|adalah|:|=|to)?\s*\d{{3,}}|{_A}[A-Z]{{2}}\d{{2}}(?: ?[A-Z0-9]{{4}}){{3,7}}{_Z}",
    _I,
)

# -- health, belief, family, pay: only when it is about somebody --------------------------

#: What a shop sells or a building has. Taken out first, so that "flu medicine" says nothing about a person.
_GOODS = re.compile(
    rf"{_A}(?:[\w-]+\s){{0,2}}?[\w-]+\s(?:test |drug )?(?:strips?|kits?|tablets?|syrup|products?|supplies|equipment|beds?|masks?|vaccines?|insurance|shelf|catalogue|department|oil|butter|street|road)s?{_Z}"
    rf"|{_A}(?:flu|fever|cough|cold|diabetes|allergy|asthma|cancer|headache)\s(?:medicine|medication|season|drugs?|jabs?|shots?|treatment|cream|spray)s?{_Z}"
    rf"|{_A}(?:ubat|jualan|stok|produk|alat|kit|krim|topeng|jalan)\s\w+(?:\s\w+)?|(?:\u611f\u5192|\u9000\u70e7|\u6b62\u75db|\u7cd6\u5c3f\u75c5|\u8fc7\u654f|\u764c\u75c7)(?:\u836f|\u85e5|\u8bd5\u7eb8|\u7528\u54c1|\u53e3\u7f69)",
    _I,
)
_HEALTH = re.compile(
    rf"{_A}(?:pregnan\w*|miscarriage|cancer|tumou?r|leuk\w*|diabet\w*|hiv|aids|depress\w*|anxiety|therap(?:y|ist)|counsell?ing|psychiatr\w*|medication|diagnos\w*|surgery|surgeon|"
    r"(?:had|having|has|needs|after|for) (?:an|his|her|the) operation|illness|(?:falls?|fell|taken|very|seriously|critically|is|was) ill|sick(?:ness)?|unwell|flu|influenza|fever|covid\S*|dengue|malaria|tubercul\w*|"
    r"(?:a|bad|with|down with) (?:cold|cough)|infect(?:ed|ion)|hospital\w*|clinic appointment|(?:sees?|seeing|saw|to) (?:a|the|his|her) (?:doctor|therapist|specialist)|medical (?:leave|condition|history|check\S*)|mc|disab(?:led|ility)|"
    r"stroke|epilep\w*|asthma\w*|migraines?|allerg\w*|mental health|rehab\w*|chemo\w*|dialysis|bipolar|autis\w*|adhd|dyslexi\w*|ptsd|dementia|burn(?:ed|t)?[ -]?out|blood pressure|heart (?:attack|condition|problem|disease)|"
    r"(?:bad|hurt|injured|broken?|sprained) (?:his |her |their |my |a |an )?(?:back|leg|arm|knee|foot|ankle|wrist|hand|hip|shoulder|neck)|injur(?:y|ed)|wheelchair|kidney|liver|food poisoning|antidepress\w*|expecting (?:a baby|twins)|on (?:pills|medication|insulin|crutches)|heart (?:trouble|surgery)|(?:had|having|in) labou?r|drug test|not well|poor health|"
    r"demam|selesema|batuk|sakit|cuti sakit|hamil|mengandung|keracunan|masalah (?:jantung|buah pinggang|kesihatan)|keguguran|kanser|kencing manis|darah tinggi|denggi|strok|kemurungan|pembedahan|dibedah|masuk hospital|alahan|asma|kurang upaya|"
    rf"kecederaan|cedera){_Z}|\u6000\u5b55|\u61f7\u5b55|\u6d41\u4ea7|\u764c|\u80bf\u7624|\u751f\u75c5|\u75c5\u5047|\u611f\u5192|\u6d41\u611f|\u53d1\u70e7|\u767c\u71d2|\u54b3\u55fd|\u65b0\u51a0|\u6291\u90c1|\u6291\u9b31|\u7126\u8651\u75c7|\u7cd6\u5c3f\u75c5|\u9ad8\u8840\u538b|\u9ad8\u8840\u58d3|\u5fc3\u810f\u75c5|\u4e2d\u98ce|\u54ee\u5598|\u8fc7\u654f|\u904e\u654f|\u624b\u672f|\u624b\u8853|\u4f4f\u9662|\u770b\u533b\u751f|\u770b\u91ab\u751f|\u5316\u7597|\u6b8b\u75be|\u6b8b\u969c|\u53d7\u4f24|\u9aa8\u6298|\u827e\u6ecb|\u98df\u7269\u4e2d\u6bd2|\u5fc3\u810f(?:\u6709|\u4e0d)|\u8eab\u4f53\u4e0d|\u4e0d\u8212\u670d|\u5fe7\u90c1|\u80be|\u809d",
    _I,
)
_LIFE = re.compile(
    rf"{_A}(?:divorc\w*|affair|girlfriend|boyfriend|marriage|married|wedding|engaged to|dating|split up|separated|single (?:mother|father|parent)|custody|"
    r"religio\w*|church|mosque|temple|muslim|islam|christian\w*|catholic|protestant|buddhis[tm]|hindu\w*|sikh|taois[tm]|jewish|atheis[tm]|converted|prays?|"
    r"politic\w*|vot(?:es?|ed|ing) (?:for|against)|supporter of|member of (?:the )?(?:party|union|umno|dap|pas|pkr|pap|wp)|"
    r"sexual\w*|homosexual|gay|lesbian|queer|transgender|bankrupt\w*|in debt|owes? money|mortgage|personal loan|(?:not|never) eat|eats (?:no|pork|beef)|loan shark|gambl\w*|criminal record|arrested|convicted|prison|jail|"
    r"drinks? too much|drinking problem|alcoholi\w*|drunk|addict\w*|on drugs|takes drugs|home address|lives (?:at|alone|with)|date of birth|(?:was )?born (?:on|in)|years old|fast(?:s|ing) (?:during|in|for|on|every)|first marriage|ex-?(?:wife|husband)|(?:has|have) (?:\w+ )?(?:children|kids|a baby|a son|a daughter)|pregnan\w*|"
    r"(?:is|are) (?:a |an )?(?:malay|chinese|indian|tamil|eurasian)(?= by race|\s*[.,;]|\s*$)|"
    r"bercerai|cerai|berkahwin|kahwin|bertunang|beragama|islam|kristian|penganut|undi|mengundi|berhutang|hutang|along|muflis|bankrap|makan babi|berpuasa|perkahwinan|(?:ada|mempunyai) (?:\w+ )?anak|judi|kaki judi|penjara|ditangkap|mabuk|dadah|gay|"
    rf"tinggal di){_Z}|\u79bb\u5a5a|\u96e2\u5a5a|\u7ed3\u5a5a|\u7d50\u5a5a|\u5206\u624b|\u5916\u9047|\u540c\u6027\u604b|\u540c\u6027\u6200|\u4fe1\u6559|\u4fe1\u4f5b|\u4f5b\u6559|\u57fa\u7763|\u5929\u4e3b\u6559|\u7a46\u65af\u6797|\u56de\u6559|\u4f0a\u65af\u5170|\u5370\u5ea6\u6559|\u9053\u6559\u5f92|\u6295\u7968\u7ed9|\u6295\u7968\u7d66|\u515a\u5458|\u8d4c\u535a|\u8ced\u535a|\u597d\u8d4c|\u9157\u9152|\u5438\u6bd2|\u7834\u4ea7|\u7834\u7522|\u6b20\u503a|\u5750\u7262|\u88ab\u6355|\u4f4f\u5740|\u732a\u8089|\u5403\u7d20|\u5b88\u658b|\u658b\u6212|\u524d\u59bb|\u524d\u592b|\u4e2a\u5b69\u5b50|\u51fa\u751f|\u5438\u6bd2",
    _I,
)
_MONEY = r"(?:rm|myr|sgd|usd|s\$|us\$|\$)?\s?\d[\d,.]*\s?k?"
_PAY = re.compile(
    rf"{_A}(?:salary|salaries|earns?|earning|wages?|payslip|take-home|bonus|pay (?:is|was|went|rise|raise|cut|slip|grade)|(?:gets?|makes?|paid|on) {_MONEY} (?:a|per|every|each) (?:month|year|hour|week|day)|"
    rf"gaji|pendapatan|upah|bonus|dibayar {_MONEY} (?:sebulan|setahun|seminggu|sehari|sejam)){_Z}|\u5de5\u8d44|\u5de5\u8cc7|\u85aa\u6c34|\u6708\u85aa|\u5e74\u85aa|\u5956\u91d1|(?:\u8d5a|\u8cfa|\u6323)[^\u3002\n]{{0,4}}\d",
    _I,
)

# -- is it about somebody ------------------------------------------------------------

_SOMEBODY = re.compile(
    rf"{_A}(?:he|she|his|her|him|they|their|my|i|i'm|me|wife|husband|son|daughter|mother|father|staff|colleague|boss|dia|beliau|saya|isteri|suami|anak|ibunya|bapanya|encik|puan){_Z}"
    r"|\u4ed6|\u5979|\u6211(?!\u4eec|\u5011)|\u8001\u677f|\u8001\u95c6|\u540c\u4e8b|\u592a\u592a|\u5148\u751f|\u8001\u5a46|\u8001\u516c|\u59bb\u5b50|\u4e08\u592b|\u5973\u513f|\u5973\u5152|\u513f\u5b50|\u5152\u5b50|\u5988\u5988|\u7238\u7238|\u5c0f[\u4e00-\u9fff](?=[^\u4e00-\u9fff]|[\u4e00-\u9fff])(?<!\u5c0f\u65f6)(?<!\u5c0f\u5fc3)|\u963f[\u4e00-\u9fff]|[\u4e00-\u9fff](?:\u7ecf\u7406|\u7d93\u7406|\u8001\u5e08|\u5c0f\u59d0|\u5973\u58eb)",
    _I,
)
_NOT_A_NAME = (
    "our we the this that these those a an all every each some many most any no it its there here when if please and but or in on at for from with to of by as after before "
    "customers suppliers people everybody everyone nobody salary salaries wages pay payment invoices orders deliveries staff sick medical flu fever dengue office warehouse store shop marketing sales finance hr "
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december "
    "kami kita gudang gaji cuti ubat pelanggan pembekal pekerja staf semua setiap hari harga stok barang produk bank pejabat kedai kod nombor akaun bayar invois penghantaran jualan bonus sakit demam hospital klinik tutup "
    # towns and places a small company here speaks of
    "klang ipoh johor penang selangor melaka malacca kuala lumpur kl pj petaling shah alam subang puchong cyberjaya putrajaya seremban kuantan kuching sabah sarawak miri kedah perak perlis "
    "kelantan terengganu pahang singapore jurong changi tuas woodlands malaysia indonesia jakarta batam china shenzhen shanghai thailand bangkok vietnam jalan taman lorong bandar kampung "
    "bolts goods parts trucks lorries boxes pallets stock samples prices quotes emails calls meetings reports slides tables lists files netie excel word powerpoint whatsapp"
).split()
_A_FIRM = re.compile(rf"{_A}(?:sdn|bhd|pte|ltd|llp|inc|co|company|clinic|klinik|pharmacy|farmasi|hospital|medical|trading|hardware|supplies|enterprise|group|holdings|sons|homes|bank|branch|warehouse|store|shop|team|department|centre|center|street|road){_Z}", _I)
_NAME = re.compile(r"(?:^|[.!?;:,]\s+|\b(?:that|and|bahawa|dan|pay|bayar|ke akaun|isteri|anak)\s+)((?:[A-Z][a-z]+(?:-[A-Z][a-z]+)?)(?:\s[A-Z][a-z]+){0,3})(?='s\b|\s+[a-z]|\s+\d|\s+RM|[\u4e00-\u9fff])")
_SURNAME = re.compile("(?:^|[\u3002,,;:])\\s*[\u738b\u674e\u5f20\u5f35\u5218\u5289\u9648\u9673\u6768\u694a\u9ec4\u9ec3\u8d75\u8d99\u5434\u5433\u5468\u5f90\u5b59\u5b6b\u9a6c\u99ac\u6731\u80e1\u6797\u90ed\u4f55\u9ad8\u7f57\u7f85\u90d1\u912d\u6881\u8c22\u8b1d\u5b8b\u5510\u8bb8\u8a31\u97e9\u97d3\u9093\u9127\u51af\u99ae\u66f9\u5f6d\u66fe\u8427\u856d\u7530\u8463\u6f58\u8881\u8521\u848b\u8523\u4f59\u4e8e\u675c\u53f6\u8449\u7a0b\u9b4f\u82cf\u8607\u5415\u5442\u4e01\u4efb\u5362\u76e7\u59da\u6c88\u949f\u9418\u59dc\u5d14\u8c2d\u8b5a\u9646\u9678\u8303\u6c6a\u5ed6\u77f3\u97e6\u97cb\u8d3e\u8cc8\u590f\u5085\u65b9\u90b9\u9112\u718a\u767d\u5b5f\u79e6\u90b1\u4faf\u6c5f\u5c39\u859b][\u4e00-\u9fff]{1,2}(?=\u6000|\u61f7|\u751f|\u5f97|\u6709|\u662f|\u5728|\u4f4f|\u79bb|\u96e2|\u7ed3|\u7d50|\u611f|\u53d1|\u767c|\u4fe1|\u7684|\u521a|\u525b|\u4eca|\u6628|\u8bf7|\u8acb|\u56e0|\u6bcf|\u6b20|\u597d|\u559c|\u6295|\u505a|\u52a8|\u53d7)")


#: After a word with a capital that may only be the start of a sentence: what is said of persons.
_OF_A_PERSON = re.compile(
    r"'s\b|\s+(?:is|was|has|had|does|did|cannot|can't|will|would|must|also|often|never|always|still|just|now|got|went|came|[a-z]{2,}(?:s|ed))\b|\s+(?:ada|kena|sedang|tidak|tak|sudah|telah|masih|baru|pakai|takut|pernah|suka|mahu|dibayar|asal|orang|berasal)\b|[\u4e00-\u9fff]"
)


def _names_in(text: str, *, sure: bool = False) -> bool:
    """``sure``: one word at the start of a sentence counts only when it is spoken of like a person."""
    for found in _NAME.finditer(text):
        words = found[1].split()
        while words and (words[0].lower() in _NOT_A_NAME or words[0].lower().removesuffix("s") in _NOT_A_NAME):  # a sentence starts with a capital too
            words = words[1:]
        if sure and len(words) == 1 and not _OF_A_PERSON.match(text, found.end(1)):
            continue
        if words and not _A_FIRM.search(text[found.start(1) : found.end(1) + 12]):
            return True
    return bool(_SURNAME.search(text))


#: What a sentence about a colleague may be about.
_WORK = re.compile(
    rf"{_A}(?:look(?:s|ed)? after|take(?:s)? care of|handl\w*|manag\w*|approv\w*|sign(?:s|ed)?|call(?:s|ed)?|phones?|visit\w*|sells?|sold|buys?|orders?|driv\w*|deliver\w*|check(?:s|ed)?|counts?|packs?|opens?|closes?|runs?|"
    r"leads?|reports?|trains?|teach\w*|prepar\w*|writes?|sends?|send|does (?!not)|responsible|in charge|contact|works?|working|covers?|helps?|reads?|speaks?|knows?|uses?|using|prefers?|likes?|wants?|needs?|asks?|decides?|joins?|joined|starts?|"
    r"(?:on|annual) leave|away|back on|manager|director|accountant|engineer|driver|owner|sales\w*|buyer|head of|lead|assistant|clerk|supervisor|technician|replac\w*|extension|desk|shift|email|office|warehouse|customers?|suppliers?|"
    r"invoices?|orders?|stock|reports?|slides?|tables?|figures?|quotes?|deals?|tasks?|projects?|meetings?|budget|goods|files?|keeps?|picks?|means?|says?|titles?|give|gives|tell|copy|(?:repl(?:y|ies)|answers?|complaints?|claims?|dates?|deadline|quotes?|prices?|pays (?:by|in|on|within|late|for|the)|within \\d+ days?|every (?:day|week|month|morning)|on (?:mon|tues|wednes|thurs|fri)days?|"
    r"plans?|designs?|repairs?|installs?|cleans?|moves?|moved to|loads?|unloads?|scans?|updates?|reviews?|chases?|collects?|studies|training|certificate|experience|languages?|speaks|time zone|remote(?:ly)?|from home|part[- ]time|full[- ]time|intern|"
    r"partner|agent|broker|landlord|lawyer|auditor|accounts|finance|marketing|purchasing|operations|logistics|hr|it|staff|team|branch|room|counter|machine|forklift|lorry|truck|van|system|software|excel|email|whatsapp|format|colou?rs?|font|charts?|language)|"
    r"menjaga|jaga|urus\w*|menguruskan|lulus\w*|pandu|memandu|telefon|hubungi|jual|beli|pesan|hantar|periksa|semak|kira|buka|tutup|bekerja|kerja|bertanggungjawab|orang hubungan|pengurus|pemandu|akauntan|cuti (?:pada|tahunan)|suka|mahu|guna|perlu|tulis|bantu|latih|syif|"
    rf"pelanggan|pembekal|invois|stok|laporan|balas|jawab|aduan|tuntutan|tarikh|tajuk|harga|bayar|pejabat|gudang|mesyuarat|projek|sebut harga|kontrak|mesin|sistem|jadual|setiap (?:hari|minggu|bulan|pagi)|"
    rf"kontraktor|ejen|pemilik|pasukan|cawangan|kilang){_Z}|\u8d1f\u8d23|\u8ca0\u8cac|\u7ba1\u7406|\u7ba1|\u5904\u7406|\u8655\u7406|\u6279\u51c6|\u7b7e|\u7c3d|\u6253\u7535\u8bdd|\u6253\u96fb\u8a71|\u8054\u7cfb|\u806f\u7e6b|\u5f00\u8d27\u8f66|\u9001\u8d27|\u9001\u8ca8|\u5356|\u8ce3|\u4e70|\u8cb7|\u8ba2|\u8a02|\u68c0\u67e5|\u6aa2\u67e5|\u76d8\u70b9|\u4e0a\u73ed|\u4f11\u5047|\u5e74\u5047|\u503c\u73ed|\u559c\u6b22|\u559c\u6b61|\u60f3\u8981|\u7528|\u4f1a\u8bf4|\u7ecf\u7406|\u7d93\u7406|\u4f1a\u8ba1|\u6703\u8a08|\u53f8\u673a|\u4e3b\u7ba1|\u5199|\u5beb|\u51c6\u5907|\u6e96\u5099|\u5e2e|\u5e6b|\u57f9\u8bad|\u5ba2\u6237|\u5ba2\u6236|\u4f9b\u5e94\u5546|\u53d1\u7968|\u5e93\u5b58|\u8ba2\u5355|\u62a5\u544a|\u56de\u590d|\u56de\u7b54|\u6295\u8bc9|\u65e5\u671f|\u6807\u9898|\u4ef7|\u5408\u540c|\u4f1a\u8bae|\u9879\u76ee|\u7cfb\u7edf|\u4ed3\u5e93|\u529e\u516c\u5ba4|\u8001\u677f|\u56e2\u961f|\u5206\u5e97|\u6bcf\u5929|\u6bcf\u5468|\u6bcf\u6708|\u683c\u5f0f|\u8868\u683c|\u56fe\u8868|\u4ed8\u6b3e|\u4ee3\u7406|\u623f\u4e1c|\u5f8b\u5e08|\u5ba1\u8ba1|\u7ef4\u4fee|\u5b89\u88c5|\u51fa\u5dee|\u82f1\u8bed|\u82f1\u6587|\u4e2d\u6587|\u9a6c\u6765",
    _I,
)
_THEY = re.compile(rf"{_A}(?:he|she|his|her|him|dia|beliau){_Z}|\u4ed6(?!\u4eec|\u5011)|\u5979(?!\u4eec|\u5011)", _I)


def about_somebody(text: str, names: Iterable[str] = ()) -> bool:
    return bool(_SOMEBODY.search(text)) or _names_in(text) or _named(text, names)


def _named(text: str, names: Iterable[str]) -> bool:
    known = {p for n in names for p in (n, *n.split()) if len(p) > 1}
    return any(re.search(rf"{_A}{re.escape(n)}{_Z}", text, _I) for n in known)


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def never_kept(text: str, names: Iterable[str] = (), firms: Iterable[str] = (), *, only_work: bool = True) -> str:
    """Why this may not be kept, in one sentence, or nothing. ``only_work``: about a person, only what is about work."""
    if "[hidden: a card number]" in text:
        return NO_NUMBERS
    if "[hidden: a " in text:  # covered before it came here, and what is left of the sentence is about a way in
        return NO_SECRETS
    if any(rule.search(text) for rule in (_PASS, _CODES, _WIFI, _LOGIN, _LOGIN_PAIR, _KEY, _LONG)):
        return NO_SECRETS
    if _IDENTITY.search(text) or _BANK.search(text) or any(_luhn(re.sub(r"\D", "", m[0])) for m in _CARD.finditer(text)):
        return NO_NUMBERS
    bare = _GOODS.sub(" ", text)
    if (_HEALTH.search(bare) or _LIFE.search(bare) or _PAY.search(bare)) and about_somebody(text, names):
        return NO_LIFE
    if not only_work:
        return ""
    for firm in sorted(firms, key=len, reverse=True):
        if len(firm) > 2:
            bare = re.sub(rf"{_A}{re.escape(firm)}{_Z}", " ", bare, flags=_I)
    if (_THEY.search(bare) or _named(bare, names) or _names_in(bare, sure=True)) and not _WORK.search(bare):
        return NOT_WORK
    return ""
