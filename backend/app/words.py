"""What buyers' words mean, for search.py: other names, Hindi words, plurals and spelling slips."""
import re
import unicodedata

# Words on one line mean the same to a buyer. Keep a line tight: every word on it finds all the others.
# Add a line when Admin > Browsing shows searches without an exact match that the catalogue does have.
_SAME = """
chai tea चाय
coffee कॉफी
diwali deepavali dipawali deepawali divali दिवाली दीपावली
diya deepak deepam दीया
holi होली
gulal गुलाल
rangoli kolam रंगोली
uttarayan sankranti मकर
navratri navaratri garba dandiya नवरात्रि
rakhi rakshabandhan राखी
ganpati ganesh ganesha गणेश
eid ईद
festival tyohar utsav त्योहार
festive celebration celebrate
kite patang पतंग
puja pooja prayer worship पूजा
temple mandir मंदिर
mosque masjid
church cathedral
wedding shaadi shadi marriage vivah शादी
bride dulhan दुल्हन
groom dulha bridegroom दूल्हा
family parivar परिवार
mother mom mum mummy maa माँ मां
father dad daddy papa पिता
grandparent grandmother grandma grandfather grandpa dadi nani dada nana
kid child children bachcha bachche toddler बच्चे बच्चा
baby infant newborn
boy ladka लड़का
girl ladki लड़की
woman women lady ladies female aurat mahila महिला
man men gentleman male aadmi आदमी
people person log लोग
friend dost दोस्त
elderly senior aged pensioner
happy happiness smile smiling joy joyful cheerful laughing khushi खुशी
home house ghar घर
apartment flat
kitchen rasoi रसोई
sari saree साड़ी
turban pagri pagdi safa पगड़ी
jewellery jewelry gehna ornament
earring jhumka jhumki
clothes clothing apparel garment kapde
food khana meal bhojan खाना
roti chapati chapatti phulka रोटी
thali थाली
sweet mithai dessert मिठाई
laddoo laddu ladoo ladu लड्डू
rice chawal biryani चावल
vegetable sabzi sabji सब्जी
fruit phal फल
spice masala मसाला
milk doodh दूध
water paani pani पानी
mountain pahad parvat peak पहाड़
himalaya himalayan हिमालय
river nadi नदी
sea ocean samudra समुद्र
beach seaside seashore coast
forest jungle woods जंगल
tree ped पेड़
flower phool floral फूल
rain monsoon baarish barish बारिश
sunrise dawn daybreak
sunset dusk
night raat रात
morning subah सुबह
sky aasman
village gaon rural गाँव गांव
city urban shehar shahar शहर
street road sadak सड़क
market bazaar bazar mandi बाज़ार बाजार
shop store dukaan dukan दुकान
farmer kisan किसान
farm field khet agriculture farming खेत
cow gai गाय
elephant haathi hathi हाथी
camel oont ऊँट
bird chidiya
dance nritya dancing dancer नृत्य
music sangeet संगीत
cricket क्रिकेट
yoga योग
fitness exercise workout gym
office workplace corporate daftar ऑफिस
business vyapar व्यापार
colleague coworker employee team staff
meeting conference
startup entrepreneur founder
laptop computer notebook
mobile smartphone phone cellphone फोन
money cash currency rupee paisa paise पैसा
doctor physician डॉक्टर
healthcare medical hospital clinic अस्पताल
nurse नर्स
school classroom vidyalaya स्कूल
student pupil छात्र
teacher शिक्षक
car automobile gaadi gadi गाड़ी
train railway रेल
autorickshaw rickshaw tuktuk
colour color rang रंग
colourful colorful multicolour vibrant
gold golden sona
grey gray
mumbai bombay मुंबई
bengaluru bangalore बेंगलुरु
kolkata calcutta कोलकाता
chennai madras चेन्नई
varanasi banaras benares kashi वाराणसी
delhi dilli दिल्ली
jaipur जयपुर
rajasthan राजस्थान
kerala केरल
goa गोवा
alleppey alappuzha
kochi cochin
mysuru mysore
puducherry pondicherry
odisha orissa
tajmahal taj ताजमहल
"""


def tidy(text: str) -> str:
    """One way of writing each letter. Hindi dots under letters are left out: many people don't type them."""
    text = unicodedata.normalize("NFKD", text.lower()).replace("\u093c", "")
    return unicodedata.normalize("NFC", text)


def stem(word: str) -> str:
    """The singular: "diyas" to "diya", "cities" to "city", "beaches" to "beach"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and re.search(r"(ch|sh|ss|x)es$", word):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


_MEANS: dict[str, tuple[str, ...]] = {}
for _line in _SAME.split("\n"):
    _group = tuple(tidy(w) for w in _line.split())
    for _w in _group:
        assert stem(_w) not in _MEANS, f"{_w} is on two lines"
    for _w in _group:
        _MEANS[stem(_w)] = _group

def known(word: str) -> bool:
    return word in _MEANS


_NOT_VERBS = {"evening", "morning", "wedding", "building", "ceiling", "clothing", "meeting", "painting"}


def forms(word: str) -> list[str]:
    """The ways one word may be written in a title or tag: singular, plural, -ing."""
    out = [word, word + "s", *([] if word.endswith("e") else [word + "es"])]
    if word.endswith("y"):
        out.append(word[:-1] + "ies")
    if not word.isascii():
        return [word]
    if len(word) > 5 and word.endswith("ing") and word not in _NOT_VERBS:
        base = word[:-3]
        out += [base, base + "e", base + "s", base + "es", base + "ion"]
        if base[-1] == base[-2]:  # running
            out.append(base[:-1])
    elif len(word) > 2 and word[-1] not in "aiou":
        out.append((word[:-1] if word[-1] == "e" else word) + "ing")
        if word[-1] != "e":  # run, running
            out.append(word + word[-1] + "ing")
    return out


def alternatives(word: str) -> list[str]:
    """Every form of the word and of the words that mean the same."""
    found = dict.fromkeys(forms(word))
    for other in _MEANS.get(word, ()):
        found.update(dict.fromkeys(forms(stem(other))))
    return list(found)


# --- spelling slips ---------------------------------------------------------------------------

_VOWELS = set("aeiouy")
_SOUND_ALIKE = [set(p) for p in ("vw", "sz", "ck", "bv", "jz", "kq", "gj", "td", "mn")]


def _swap(a: str, b: str) -> int:
    """Only letters people mix up count as a slip, so "horse" is never read as "house"."""
    return 1 if {a, b} <= _VOWELS or {a, b} in _SOUND_ALIKE else 9


def distance(a: str, b: str) -> int:
    """Slips between two words: a letter missing, added, swapped with its neighbour or with a similar sound."""
    before, last = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            best = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (0 if x == y else _swap(x, y)))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, before[j - 2] + 1)
            row.append(best)
        before, last = last, row
    return last[-1]


def closest(word: str, vocabulary: dict[str, tuple[str, int]]) -> str | None:
    """The catalogue word this was most likely meant to be. `vocabulary`: {stem: (as written, uses)}."""
    if len(word) < 4 or not word.isascii() or not word.isalpha():
        return None
    most = 2 if len(word) >= 8 else 1
    best = None
    for other, (_, uses) in vocabulary.items():
        # The first and last letters are nearly always typed right; asking for that avoids wild guesses.
        ends = other[0] == word[0] and (other[-1] == word[-1] or {other[-1], word[-1]} == {"i", "y"})
        if len(other) < 4 or not ends or abs(len(other) - len(word)) > most:
            continue
        d = distance(word, other)
        if d <= most and (best is None or (d, -uses, other) < best):
            best = (d, -uses, other)
    return best[2] if best else None


VOCABULARY = {w: (w, 0) for w in _MEANS if w.isascii()}  # so slips in known words work even when no title has them
