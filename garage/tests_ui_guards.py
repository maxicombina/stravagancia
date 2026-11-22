"""garage-050 F0: what no restyle may break, and the helpers that read the rendered pages."""
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.template.loader import get_template
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from test_support import contrast

from .models import Bike, Category, Item
from .services.ownership import create_inventory
from .test_html import accessible_text, find_all, parse, row_by_href, visible_text

PAGES = ("index", "bike-list", "item-list", "maintenance", "statistics", "export", "more", "add",
         "usage-ride-list", "history", "usage-profile-list", "category-list")
OTHER_ORIGIN = re.compile(r"(?:https?:)?//[^\s'\")]*", re.IGNORECASE)  # the protocol-relative form too
CHIP = '<p>Vencido <span aria-hidden="true">≥</span><span class="sr-only">al menos</span> 95 %</p>'
# D11, one skin for iOS and Android: all a system may still decide is whether something is there and the room it leaves.
FOR_ONE_SYSTEM = {"display", "height", "min-height", "padding-bottom"}


def stylesheet():
    with open(finders.find("garage/garage.css"), encoding="utf-8") as sheet:
        return sheet.read()


def rules_for_one_system(css):
    return [rule for rule in contrast.rules(css) if "data-os" in rule.selector + rule.body]  # In the body: nested in another rule.


def skin_by_system(css):
    """What the rules for one system declare beyond FOR_ONE_SYSTEM, as `selector { property }`."""
    return [f"{rule.selector} {{ {name} }}" for rule in rules_for_one_system(css)
            for name, _ in contrast.declarations(rule.body) if name.lower() not in FOR_ONE_SYSTEM]


class TextHelperTests(SimpleTestCase):
    def test_accessible_text_hears_sr_only_and_not_aria_hidden(self):
        heard = accessible_text(parse(CHIP))
        self.assertIn("al menos", heard)
        self.assertNotIn("≥", heard)

    def test_visible_text_shows_neither(self):
        shown = visible_text(parse(CHIP))
        self.assertNotIn("al menos", shown)
        self.assertNotIn("≥", shown)

    def test_everything_else_stays_in_order_in_both(self):
        self.assertEqual(accessible_text(parse(CHIP)), "Vencido al menos 95 %")
        self.assertEqual(visible_text(parse(CHIP)), "Vencido 95 %")

    def test_empty_input_has_no_text_and_no_elements(self):
        for html in ("", "   \n "):
            with self.subTest(html=html):
                self.assertEqual(visible_text(parse(html)), "")
                self.assertEqual(accessible_text(parse(html)), "")
                self.assertEqual(find_all(parse(html)), [])

    def test_text_is_unescaped_with_its_whitespace_collapsed(self):
        self.assertEqual(visible_text(parse("<p>  En\n    &lt;Gravel&gt; &amp;\t más </p>")), "En <Gravel> & más")

    def test_adjacent_elements_are_not_separated(self):
        # Like inline elements on the screen: only the template's own whitespace separates them.
        self.assertEqual(visible_text(parse("<b>a</b><i>b</i> <i>c</i>")), "ab c")

    def test_sr_only_inside_aria_hidden_is_silent(self):
        self.assertEqual(accessible_text(parse('<span aria-hidden="true"><span class="sr-only">x</span></span>')), "")

    def test_the_node_itself_can_be_the_hidden_one(self):
        hidden = find_all(parse('<svg class="ring" aria-hidden="true"><text>95 %</text></svg>'), "svg")[0]
        self.assertEqual(visible_text(hidden), "")
        self.assertEqual(accessible_text(hidden), "")
        hidden = find_all(parse('<span class="sr-only">x</span>'), "span")[0]
        self.assertEqual(visible_text(hidden), "")
        self.assertEqual(accessible_text(hidden), "x")

    def test_aria_hidden_false_hides_nothing(self):
        root = parse('<span aria-hidden="false">x</span>')
        self.assertEqual(visible_text(root), "x")
        self.assertEqual(accessible_text(root), "x")

    def test_the_hidden_attribute_hides_from_everyone(self):
        root = parse("<p>a<aside hidden>b</aside></p>")
        self.assertEqual(visible_text(root), "a")
        self.assertEqual(accessible_text(root), "a")

    def test_code_comments_and_the_head_are_not_text(self):
        root = parse("<!doctype html><html><head><title>T</title><style>a{}</style></head>"
                     "<body><!-- nota --><script>x()</script>Hola</body></html>")
        self.assertEqual(visible_text(root), "Hola")
        self.assertEqual(accessible_text(root), "Hola")


class FindAllTests(SimpleTestCase):
    def test_a_class_is_a_whole_word_not_a_substring(self):
        self.assertEqual(find_all(parse('<span class="entry-name">x</span>'), cls="entry"), [])

    def test_several_classes_are_all_required_in_any_order_and_others_are_allowed(self):
        root = parse('<a class="st-due compact entry" id="full"></a><a class="entry" id="plain"></a>')
        self.assertEqual([node.attrs["id"] for node in find_all(root, cls="entry compact")], ["full"])

    def test_tag_and_attributes_narrow_the_search(self):
        root = parse('<a class="x" href="/a/" aria-current="page"></a><a class="x" href="/b/"></a><span class="x"></span>')
        self.assertEqual(len(find_all(root, cls="x")), 3)
        self.assertEqual(len(find_all(root, "a", cls="x")), 2)
        self.assertEqual([node.attrs["href"] for node in find_all(root, "a", href="/b/")], ["/b/"])

    def test_an_underscore_in_an_attribute_name_stands_for_a_hyphen(self):
        root = parse('<a aria-current="page" href="/a/"></a><a href="/b/"></a>')
        self.assertEqual([node.attrs["href"] for node in find_all(root, aria_current="page")], ["/a/"])
        self.assertEqual(find_all(root, aria_current="step"), [])

    def test_true_means_present_with_any_value(self):
        root = parse('<svg id="a" aria-hidden="true"></svg><svg id="b"></svg><input id="c" disabled>')
        self.assertEqual([node.attrs["id"] for node in find_all(root, "svg", aria_hidden=True)], ["a"])
        self.assertEqual([node.attrs["id"] for node in find_all(root, disabled=True)], ["c"])

    def test_descendants_in_document_order_without_the_node_itself(self):
        root = parse('<div id="outer"><div id="first"><div id="nested"></div></div><div id="last"></div></div>')
        outer = find_all(root, "div")[0]
        self.assertEqual(outer.attrs["id"], "outer")
        self.assertEqual([node.attrs["id"] for node in find_all(outer, "div")], ["first", "nested", "last"])

    def test_void_and_self_closed_elements_hold_nothing(self):
        root = parse('<p><input name="a"><br><svg><use href="#i"/></svg><span>x</span></p>')
        for tag in ("input", "br", "use"):
            with self.subTest(tag=tag):
                self.assertEqual(find_all(find_all(root, tag)[0], "span"), [])
        self.assertEqual(visible_text(find_all(root, "p")[0]), "x")

    def test_unbalanced_markup_keeps_its_text(self):
        root = parse("<div><span>a</div></b>b<p>c")
        self.assertEqual(visible_text(find_all(root, "div")[0]), "a")  # </div> closes the open <span> too
        self.assertEqual(visible_text(root), "abc")


class RowByHrefTests(SimpleTestCase):
    ROWS = ('<ul><li><a class="entry compact" href="/garage/items/1/"><span class="entry-name">Cadena</span></a></li>'
            '<li><a class="entry" href="/garage/items/1/edit/"><span class="entry-name">Editar</span></a></li>'
            '<li><a class="entry" href="/x/?a=1&amp;b=2"><span class="entry-name">Con query</span></a></li></ul>'
            '<a href="/garage/items/2/">Enlace suelto</a>')

    def test_the_row_with_exactly_that_link(self):
        self.assertEqual(visible_text(row_by_href(self.ROWS, "/garage/items/1/")), "Cadena")

    def test_the_link_is_compared_unescaped(self):
        self.assertEqual(visible_text(row_by_href(self.ROWS, "/x/?a=1&b=2")), "Con query")

    def test_no_row_fails_saying_which(self):
        for href in ("/garage/items/9/", "/garage/items/2/", ""):  # nothing there; a link that is not a row; empty
            with self.subTest(href=href), self.assertRaisesRegex(AssertionError, "0 rows"):
                row_by_href(self.ROWS, href)

    def test_two_rows_with_the_same_link_never_pick_one_silently(self):
        html = '<a class="entry" href="/a/">x</a><a class="entry" href="/a/">y</a>'
        with self.assertRaisesRegex(AssertionError, "2 rows"):
            row_by_href(html, "/a/")


class PageGuardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("guard-user", password="test-only-password")
        category = create_inventory(cls.user, Category, name="Cadenas")
        create_inventory(cls.user, Bike, name="Carretera")
        create_inventory(cls.user, Item, name="Cadena 11v", category=category)

    def setUp(self):
        self.client.force_login(self.user)

    def page(self, name):
        response = self.client.get(reverse("garage:" + name))
        self.assertEqual(response.status_code, 200)
        return parse(response.content.decode())

    def test_every_page_has_one_navigation_with_five_tabs(self):
        for name in PAGES:
            with self.subTest(name=name):
                navigations = find_all(self.page(name), "nav", cls="tabbar")
                self.assertEqual(len(navigations), 1)
                self.assertEqual(len(find_all(navigations[0], "a", cls="tab")), 5)

    def test_the_brand_of_the_sidebar_is_a_name_and_not_a_link(self):
        # D13: a link would be one more stop for the keyboard, and a sixth destination in a list of five.
        for name in PAGES:
            with self.subTest(name=name):
                navigation = find_all(self.page(name), "nav", cls="tabbar")[0]
                brands = find_all(navigation, cls="brand")
                self.assertEqual([(brand.tag, visible_text(brand)) for brand in brands], [("span", "Garage")])
                self.assertEqual(find_all(brands[0], "a"), [])
                self.assertEqual(len(find_all(navigation, "a")), 5)

    def test_the_sidebar_is_the_tab_bar_itself_and_not_a_second_navigation(self):
        # D13, the alternative it rejects: a second <nav> repeats every section for a screen reader and leaves two tabs marked as the current one.
        for name in PAGES:
            with self.subTest(name=name):
                root = self.page(name)
                with_sections = [navigation for navigation in find_all(root, "nav") if find_all(navigation, "a", cls="tab")]
                self.assertEqual(len(with_sections), 1)
                self.assertEqual(len(find_all(root, "a", cls="tab")), 5)
                self.assertEqual(len(find_all(root, "a", cls="tab", aria_current="page")), 1)
                self.assertEqual(len(find_all(root, cls="brand")), 1)
                self.assertEqual(find_all(with_sections[0])[0].attrs.get("class"), "brand", "the name goes above the tabs")

    def test_stylesheets_and_preconnects_stay_on_this_origin(self):
        def links_with(root, rel):
            return [link for link in find_all(root, "link") if rel in link.attrs.get("rel", "").lower().split()]

        for name in PAGES:
            with self.subTest(name=name):
                root = self.page(name)
                self.assertTrue(links_with(root, "stylesheet"), "a page without stylesheets proves nothing")
                hrefs = [link.attrs.get("href", "") for rel in ("stylesheet", "preconnect") for link in links_with(root, rel)]
                self.assertEqual([href for href in hrefs if urlsplit(href).scheme or urlsplit(href).netloc], [])

    def test_a_search_box_shows_its_whole_name_on_the_narrowest_phone(self):
        # The placeholder is the only visible name of the field, and one that does not fit is cut with no ellipsis.
        # At 320 px the field leaves 169 px, and this font takes up to 8,4 px a character: 199 px for 25, 151 for 18, 136 for 17.
        for name in ("usage-ride-list", "bike-list", "item-list"):
            with self.subTest(name=name):
                boxes = find_all(self.page(name), "input", id="q")
                self.assertEqual(len(boxes), 1)
                self.assertLessEqual(len(boxes[0].attrs["placeholder"]), 20, boxes[0].attrs["placeholder"])

    def test_the_css_names_no_other_origin(self):
        self.assertEqual(OTHER_ORIGIN.findall(stylesheet()), [])

    def test_each_system_keeps_what_works_differently_on_it(self):
        # D11: the add button, the way back and the install steps. Both versions go in the page and the stylesheet hides one.
        def uses(root, tag, cls):
            return [use.attrs["href"] for node in find_all(root, tag, cls=cls) for use in find_all(node, "use")]

        home, menu, more = self.page("index"), self.page("add"), self.page("more")
        self.assertEqual(uses(home, "a", "icon-btn only-ios"), ["#i-plus"])
        self.assertEqual(uses(home, "a", "fab only-android"), ["#i-plus"])
        self.assertEqual(uses(menu, "svg", "ic only-ios"), ["#i-chev-left"])
        self.assertEqual(uses(menu, "svg", "ic only-android"), ["#i-arrow-left"])
        self.assertIn("Compartir", visible_text(find_all(more, "p", cls="only-ios")[0]))
        self.assertIn("Instalar app", visible_text(find_all(more, "p", cls="only-android")[0]))
        css = stylesheet()
        for selector, display in ((".only-android", "none !important"), ('html[data-os="android"] .only-ios', "none !important"),
                                  ('html[data-os="android"] .only-android:not([hidden])', "revert !important")):
            with self.subTest(selector=selector):
                self.assertEqual(contrast.declared(css, selector).get("display"), display)

    def test_the_service_worker_leaves_photos_to_the_network(self):
        body = self.client.get(reverse("garage:service-worker")).content.decode()
        self.assertIn("url.pathname.startsWith('/garage/photos/')", body)


class WayBackTests(SimpleTestCase):
    def test_a_long_name_stays_in_the_bar(self):
        # A name takes up to 150 characters: 5 lines at 320 px, from 33 px above the screen to 33 below the bar of 56. Two take 49,3.
        back = contrast.declared(stylesheet(), ".back > span")
        self.assertEqual(back.get("-webkit-line-clamp"), "2")
        self.assertEqual((back.get("display"), back.get("-webkit-box-orient"), back.get("overflow")), ("-webkit-box", "vertical", "hidden"))
        self.assertEqual(back.get("overflow-wrap"), "anywhere", "150 characters with no space widened the page by 930 px")

    def test_what_is_cut_off_is_still_heard(self):
        template = get_template("garage/_back.html").render({"href": "/x/", "label": "Un nombre largo"})
        link = find_all(parse(template), "a", cls="back")[0]
        self.assertEqual(link.attrs["aria-label"], "Volver a Un nombre largo")


class OneSkinTests(SimpleTestCase):
    maxDiff = None  # On failing, the guard's whole list is what says what to look at.

    def test_no_system_has_a_look_of_its_own(self):
        # D11, measured by what it asks and not by a list of selectors: such a list would only copy the stylesheet.
        css = stylesheet()
        self.assertTrue(rules_for_one_system(css), "a stylesheet with no such rules proves nothing")
        self.assertEqual(skin_by_system(css), [])

    def test_the_way_back_looks_the_same_on_both(self):
        # Spec §5, `_back.html`: in --primary and with an icon of 24 px, the chevron on iOS and the arrow on Android.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".back").get("color"), "var(--primary)")
        back_icon = contrast.declared(css, ".back .ic")
        self.assertEqual((back_icon.get("width"), back_icon.get("height")), ("24px", "24px"))


class SkinBySystemTests(SimpleTestCase):
    """The guard above, on stylesheets written to catch it out: a checker that cannot fail proves nothing."""

    def test_anything_else_a_rule_for_one_system_declares_is_found(self):
        for declaration in ("color: var(--ink)", "border-radius: 24px", "font-size: 12px", "background: var(--primary-soft)",
                            "--tabbar: 70px", "transform: none", "padding: 0", "padding-top: 8px", "max-height: 6px", "BORDER-TOP: 0"):
            with self.subTest(declaration=declaration):
                self.assertEqual(len(skin_by_system(f'html[data-os="android"] .x {{ {declaration}; }}')), 1)

    def test_only_what_is_there_and_the_room_it_leaves_is_allowed(self):
        css = """html[data-os="android"] .a { display: revert !important; }
                 html:not([data-os="android"]) .b { height: 6px; min-height: 0; padding-bottom: 96px; }"""
        self.assertEqual(skin_by_system(css), [])

    def test_every_way_of_writing_the_attribute_counts(self):
        for selector in ('html[data-os="ios"] .x', "html[data-os='ios'] .x", "html[data-os=ios] .x", ':root[data-os="android"]',
                         'html:not([data-os="android"]) .x'):
            with self.subTest(selector=selector):
                self.assertEqual(skin_by_system(f"{selector} {{ color: var(--ink); }}"), [f"{selector} {{ color }}"])

    def test_one_system_in_a_list_is_enough(self):
        self.assertEqual(len(skin_by_system('.a, html[data-os="android"] .b { color: var(--ink); }')), 1)

    def test_a_rule_inside_an_at_rule_is_found(self):
        css = """@media (min-width: 900px) { html[data-os="android"] .a { color: var(--ink); } }
                 @supports (display: grid) { @media print { html[data-os="ios"] .b { margin: 0; } } }"""
        self.assertEqual(skin_by_system(css), ['html[data-os="android"] .a { color }', 'html[data-os="ios"] .b { margin }'])

    def test_a_rule_nested_in_another_is_found(self):
        self.assertEqual(len(skin_by_system('.a { html[data-os="android"] & { color: var(--ink); } }')), 1)

    def test_every_declaration_is_listed_not_just_the_first(self):
        self.assertEqual(skin_by_system('html[data-os="android"] .a { color: red; display: none; margin: 0 }'),
                         ['html[data-os="android"] .a { color }', 'html[data-os="android"] .a { margin }'])

    def test_comments_and_rules_for_everyone_are_left_out(self):
        css = """/* html[data-os="android"] .a { color: red; } */
                 .a { color: var(--ink); /* data-os */ }"""
        self.assertEqual(rules_for_one_system(css), [])

    def test_an_empty_stylesheet_has_nothing_to_list(self):
        self.assertEqual(skin_by_system(""), [])


class TightRoomTests(SimpleTestCase):
    def test_a_figure_of_a_tile_can_go_on_to_a_second_line(self):
        # On a tile with a background, the next tile paints over what sticks out: «máx 1.234», of 3 figures at 320 px, lost its last digit.
        self.assertNotEqual(contrast.declared(stylesheet(), ".stats b").get("white-space"), "nowrap")

    def test_a_long_word_in_a_name_on_the_ride_review_wraps(self):
        # «SantaCruzHightowerCC2026» widened the page by 67 px at 390 px, as a bike and as a piece of gear.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".switches label > span").get("overflow-wrap"), "anywhere")
        tile = contrast.declared(css, ".choice:not(.icons) label > span")
        # Not `anywhere`: it would lower the minimum width that keeps an ordinary word whole, «desconocid/a» or «Stumpjumpe/r» on a phone.
        self.assertEqual((tile.get("overflow-wrap"), tile.get("width")), ("break-word", "min-content"))
        self.assertNotIn("overflow-wrap", contrast.declared(css, ".choice label"))

    def test_a_long_serial_number_wraps(self):
        # Up to 150 characters and no spaces, like a brand or a model: 40 of them widened the page by 89 px at 320 px, and 150 by 861 px at 1280 px in a bike's column.
        self.assertEqual(contrast.declared(stylesheet(), ".page dd").get("overflow-wrap"), "anywhere")

    def test_the_chip_of_a_bike_header_can_go_on_to_a_second_line(self):
        # garage-053 D16: at 320 px, «2 avisos pospuestos» on one line ran 9 px past the header's card, and took the line above with it.
        self.assertEqual(contrast.declared(stylesheet(), ".bike-hero .chip").get("white-space"), "normal")



class FieldRowTests(SimpleTestCase):
    def test_the_two_boxes_stay_level_whatever_the_columns_hold(self):
        # With `align-items: end` a rejected «Tiempo» dropped the box of «Unidad» 54,6 px at 320 px. And a label on two lines must not stretch the one beside it.
        css = stylesheet()
        self.assertNotIn("align-items", contrast.declared(css, ".field-row"))
        field = contrast.declared(css, ".field-row .field")
        self.assertEqual(field.get("grid-template-rows"), "subgrid")
        self.assertEqual(field.get("row-gap"), "0", "a row left empty, with no help and no error, would leave its gap under the box")
        self.assertEqual(contrast.declared(css, ".field-row .field > label").get("align-self"), "end")

    def test_every_part_a_field_can_hold_has_a_row_of_its_own(self):
        # A subgrid adds no rows: with fewer, a help and an error would land on each other.
        self.assertEqual(contrast.declared(stylesheet(), ".field-row .field").get("grid-row"), "span 4")  # label, control, help and errors: garage/_field.html

    def test_the_next_field_keeps_the_room_of_a_loose_field(self):
        # The next label stood 4 px under the box above and 6 px over its own: it seemed to name the wrong box.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".field-row + :is(.field, .field-row)").get("margin-top"), contrast.declared(css, ".page .field")["margin"].split()[2])


class LegendTests(SimpleTestCase):
    def test_every_legend_shown_starts_where_the_rest_of_the_form_starts(self):
        # The browser gives a legend 2 px at each side: «También en esta visita» stood 2 px right of the titles and of the paragraph under it.
        css = stylesheet()
        for selector in (".together legend", ".icon-field > legend"):  # Any other legend is .sr-only.
            with self.subTest(selector=selector):
                self.assertEqual(contrast.declared(css, selector).get("padding"), "0")


class TrioTests(SimpleTestCase):
    def test_each_metric_of_a_rule_is_a_key_and_its_value(self):
        # §4.7, the .kv of the mockup: one metric on each line, with a line above it, the caption at the left and the figure at the right.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".trio").get("grid-template-columns"), "minmax(0, 1fr) auto")
        metric = contrast.declared(css, ".trio > div")
        self.assertEqual(metric.get("border-top"), "1px solid var(--line)")
        self.assertEqual(contrast.declared(css, ".trio b").get("grid-area"), "1 / 2")
        self.assertEqual(contrast.declared(css, ".trio > div > span:not(.trio-state)").get("grid-area"), "1 / 1")
        # The bar under the two, leaving its side to the word when a rule has more than one metric.
        self.assertEqual(contrast.declared(css, ".trio .bar").get("grid-column"), "1 / -1")
        self.assertEqual(contrast.declared(css, ".trio .trio-state").get("grid-area"), "2 / 2")

    def test_a_bar_across_the_card_keeps_its_ends_round(self):
        # The svg stretches to any width, its corners with it: at 768 px the ends tapered over 15 px, for a bar 5 px high.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".trio .bar").get("border-radius"), "2.5px")
        self.assertEqual(contrast.declared(css, ".trio .bar rect").get("rx"), "0")

    def test_the_bars_of_a_rule_end_at_the_same_place(self):
        # A bar is read against the others: with a column of its own in each metric, «Revisar» left one shorter than the one beside «Al día».
        self.assertEqual(contrast.declared(stylesheet(), ".trio > div").get("grid-template-columns"), "subgrid")


class ItemHeaderTests(SimpleTestCase):
    def test_the_tile_of_a_piece_is_larger_than_that_of_other_headers(self):
        css = stylesheet()
        self.assertEqual((contrast.declared(css, ".piece-hero .glyph").get("width"), contrast.declared(css, ".piece-hero .glyph").get("height")), ("64px", "64px"))
        self.assertEqual(contrast.declared(css, ".piece-hero").get("grid-template-columns"), "64px minmax(0, 1fr)")

    def test_the_chip_of_the_life_of_a_piece_is_neutral_and_sin_estrenar_is_violet(self):
        # §4.2. Explicit, not through --soft and --c: it speaks of the piece, not of a state of wear, wherever it stands.
        css = stylesheet()
        for selector, background, icon in ((".chip.life", "var(--surface-2)", "var(--ink-2)"), (".chip.life.unused", "var(--primary-soft)", "var(--primary)")):
            with self.subTest(selector=selector):
                self.assertEqual(contrast.declared(css, selector).get("background"), background)
                self.assertEqual(contrast.declared(css, f"{selector} .ic").get("color"), icon)


class ChartTests(SimpleTestCase):
    def test_a_long_mark_of_the_axis_keeps_its_first_digit(self):
        # The marks end at x=28, and at 10,5 px «15.000» measures 35: the svg cut what passed x=0, and the axis read 5.000, 0.000, 5.000 and 0.
        self.assertEqual(contrast.declared(stylesheet(), ".chart svg").get("overflow"), "visible")

    def test_the_text_of_a_chart_stays_readable_at_any_width(self):
        # The svg scales whole, its text with it: 8,3 px at 320 px, 9,6 at 360 and 22,8 from 768, larger than the title of its card (20 px).
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".chart svg").get("max-width"), "420px")  # Of 320 units: 13,8 px and 223 px high.
        self.assertEqual(contrast.declared(css, ".chart svg").get("margin-inline"), "auto")
        grown = {rule.selector: dict(contrast.declarations(rule.body)) for rule in contrast.rules(css)
                 if rule.selector in (".chart text", ".chart .val") and rule.conditions == ("@media (max-width: 389px)",)}
        self.assertEqual(set(grown), {".chart text", ".chart .val"}, "the figures too: they are the most specific")
        for selector, rule in grown.items():
            with self.subTest(selector=selector):
                self.assertIn("(390px - 100vw)", rule["font-size"])

    def test_the_months_are_kept_apart_on_the_narrowest_phone(self):
        # At 320 px «abr may» stood 0,8 px apart and «may jun» 0: read «abrmay jun». They grow at most half as much as the rest of the chart's text.
        grown = {rule.selector: dict(contrast.declarations(rule.body))["font-size"] for rule in contrast.rules(stylesheet())
                 if rule.selector in (".chart text", ".chart .months text") and rule.conditions == ("@media (max-width: 389px)",)}
        self.assertEqual(set(grown), {".chart text", ".chart .months text"})
        divisors = {selector: int(re.search(r"/\s*(\d+)\s*\)", value).group(1)) for selector, value in grown.items()}
        self.assertGreaterEqual(divisors[".chart .months text"], 2 * divisors[".chart text"])

    def test_on_a_low_view_the_chart_is_no_taller_than_what_the_bars_leave(self):
        # At 844x390 the top bar and the tab bar leave 251 px: with its bubble, a chart 223 px high would not fit; 170, of the 320 x 170 units, does.
        low = [rule for rule in contrast.rules(stylesheet()) if rule.selector == ".chart svg" and any("max-height" in condition for condition in rule.conditions)]
        self.assertEqual([dict(contrast.declarations(rule.body)).get("max-width") for rule in low], ["320px"])

    def test_a_tap_on_the_chart_paints_no_ring(self):
        # :focus-visible does not match it, but the browser's own sheet paints any focused svg: `auto 5px`, blue or white, until it loses the focus.
        self.assertEqual(contrast.declared(stylesheet(), ".chart svg:focus:not(:focus-visible)").get("outline"), "none")

    def test_the_ring_of_a_chart_goes_around_the_marks_of_its_axis(self):
        # «15.000» starts before the svg, and a ring on the svg crossed its first digit. So it goes on what holds the svg, which reaches under the marks.
        css = stylesheet()
        wrap = contrast.declared(css, ".chart")
        self.assertEqual((wrap.get("margin-left"), wrap.get("padding-left")), ("-11px", "11px"), "no change to where the svg sits")
        ring = contrast.declared(css, ".chart:has(svg:focus-visible)")
        self.assertEqual((ring.get("outline"), ring.get("outline-offset")), ("3px solid var(--focus)", "2px"))
        # 11 + 2 + 3 = 16 px, the padding of the panel: no further.
        self.assertEqual(contrast.declared(css, ".chart:has(svg:focus-visible) svg").get("outline"), "none")
        self.assertNotIn(".chart svg:focus-visible", css, "a browser without :has() keeps the ring of every focused element")

    def test_the_arrow_keys_bring_the_bubble_into_view(self):
        # At 844x390, with the chart of a bike just focused, 7 of 12 bubbles stood above the top of the screen, 2 of them entirely. Only the keys: not a scroll under a finger.
        with open(finders.find("garage/garage.js"), encoding="utf-8") as script:
            source = script.read()
        keys = source[source.index("svg.addEventListener('keydown'"):]
        self.assertEqual(keys[:keys.index("});")].count("step("), 2)
        self.assertIn("const step = index => { pick(index); tip.scrollIntoView({ block: 'nearest' });", source)

    def test_who_follows_the_arrow_keys_hears_each_month(self):
        # The chart says «Usa las flechas para ver cada mes» only to who may not see the bubble, and nothing announced it.
        with open(finders.find("garage/garage.js"), encoding="utf-8") as script:
            source = script.read()
        self.assertIn("live.setAttribute('aria-live', 'polite')", source)
        self.assertIn("live.className = 'sr-only'", source)
        step = source[source.index("const step = index =>"):source.index("svg.addEventListener('pointermove'")]
        self.assertIn("live.textContent = tip.hidden ? '' : tip.textContent", step)
        # Only the keys: a pointer moving over the chart would talk over everything.
        pick = source[source.index("const pick = index =>"):source.index("const at = clientX =>")]
        self.assertNotIn("live", pick)
        hide = source[source.index("const hide = () =>"):source.index("const pick = index =>")]
        self.assertIn("live.textContent = ''", hide)

    def test_a_bubble_that_would_stay_under_the_top_bar_opens_below_its_point(self):
        # On a tall view a tap does not scroll: with the point just under the bar, none of «septiembre 2026: 393 km» showed. Not over the bar: it would stay there while scrolling.
        with open(finders.find("garage/garage.js"), encoding="utf-8") as script:
            source = script.read()
        pick = source[source.index("const pick = index =>"):source.index("const at = clientX =>")]
        self.assertLess(pick.index("tip.style.top"), pick.index("tip.classList.toggle('below'"), "it needs to know where the bubble landed")
        self.assertIn("tip.classList.remove('below')", pick[:pick.index("tip.style.top")])
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".tip.below").get("transform"), "translate(-50%, 10px)")
        self.assertEqual(contrast.declared(css, ".tip").get("transform"), "translate(-50%, calc(-100% - 10px))")

    def test_the_bubble_goes_over_the_bars_only_where_the_chart_does_not_fit_between_them(self):
        # Lower than a phone on its side, at 568x320, the bars leave 181 px: 170 for the chart at its smallest, and no room for its bubble, of which only the lower edge would show under the top bar.
        css = stylesheet()
        low = [rule for rule in contrast.rules(css) if rule.selector == ".tip" and any("max-height" in condition for condition in rule.conditions)]
        self.assertEqual(len(low), 1)
        bubble = int(dict(contrast.declarations(low[0].body))["z-index"])
        for bar in (".appbar", ".actionbar", ".fab", ".tabbar"):
            with self.subTest(bar=bar):
                self.assertGreater(bubble, int(contrast.declared(css, bar)["z-index"]))
        # On a taller view there is no need, and a bubble left open by a tap sat on the tab bar, over «Taller», while scrolling.
        self.assertNotIn("z-index", contrast.declared(css, ".tip"))


class TimelineTests(SimpleTestCase):
    def test_the_name_and_the_figure_of_a_mount_are_what_stands_out(self):
        # As in the mockup: 16 px in --ink, the date 14 px in --ink-2. `.timeline span` reached them all: the main things of the row, in the smallest and greyest text.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".timeline span"), {})
        self.assertEqual(contrast.declared(css, ".timeline li > span > span"), {"font-size": "14px", "color": "var(--ink-2)"})
        self.assertNotIn("font-size", contrast.declared(css, ".timeline b"))
        self.assertNotIn("font-size", contrast.declared(css, ".num"), "16 px, as the body")


class RideCardTests(SimpleTestCase):
    def test_the_link_of_a_ride_fills_its_card(self):
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".page .ride-list > .card:not(.empty)").get("padding"), "0")
        row = contrast.declared(css, ".ride-list .entry")
        self.assertEqual((row.get("padding"), row.get("border-bottom"), row.get("border-radius")), ("var(--s4)", "0", "inherit"))


class ShareBarTests(SimpleTestCase):
    def test_the_radii_of_a_shape_are_lengths_every_browser_takes(self):
        # In CSS, unlike in the attribute, rx and ry are lengths: Chrome takes a bare number, Firefox drops the whole declaration.
        radii = re.findall(r"(?<![\w-])(?:rx|ry)\s*:\s*([^;}]+)", stylesheet())
        self.assertTrue(radii)
        for value in radii:
            self.assertRegex(value.strip(), r"^(?:0|[\d.]+px)$")

    def test_a_share_bar_keeps_its_ends_round_at_any_width(self):
        rules = [dict(contrast.declarations(rule.body)) for rule in contrast.rules(stylesheet()) if rule.selector == ".bar.share rect"]
        self.assertEqual(rules, [{"rx": "1px", "ry": "2.5px"}])

    def test_the_share_bars_of_a_list_end_at_the_same_place(self):
        # They are read against each other: with the width of each figure taken from its own row, a full bar ended short of the track of the next.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".rows:has(.bar.share)").get("grid-template-columns"), "48px minmax(0, 1fr) auto")
        for selector in (".rows:has(.bar.share) > li", ".rows:has(.bar.share) > li > .entry"):
            declared = contrast.declared(css, selector)
            self.assertEqual((declared.get("grid-column"), declared.get("grid-template-columns")), ("1 / -1", "subgrid"), selector)


class FoldTests(SimpleTestCase):
    def test_what_unfolds_takes_a_finger(self):
        # Inside a page this rule, as specific as `details.more > summary` and after it, is the one that counts: it left 44 px at 40.
        self.assertEqual(contrast.declared(stylesheet(), ".page details > summary").get("min-height"), "44px")

    def test_a_field_for_the_time_zone_keeps_its_own_height(self):
        self.assertEqual(contrast.declared(stylesheet(), "details.zone > summary").get("min-height"), "47px")


class TextLinkTests(SimpleTestCase):
    """The 44 px of the mockup's .card-link: a text link stands alone, with nothing around it for a finger to land on."""

    ALONE = re.compile(r'<p(?: class="[^"]*")?><a class="(link[^"]*)"[^>]*>(?:(?!</a>).)*</a></p>', re.DOTALL)

    def test_a_link_in_the_head_of_a_card_takes_a_finger_and_the_head_stays_as_low(self):
        link = contrast.declared(stylesheet(), ".sec-h > .link")
        self.assertEqual((link.get("display"), link.get("min-height")), ("inline-flex", "44px"))
        # A head without a link measures 28: the rest of the 44 reaches into the padding of the card above and the gap below, 12 px at least.
        self.assertEqual(link.get("margin-block"), "-8px")

    def test_a_link_alone_on_its_line_says_so(self):
        found = {}
        for path in Path(finders.find("garage/garage.css")).parents[2].glob("templates/garage/*.html"):
            for classes in self.ALONE.findall(path.read_text(encoding="utf-8")):
                found.setdefault(path.name, []).append(classes)
        self.assertGreaterEqual(set(found), {"_snooze_note.html", "index.html", "maintenance.html", "item_detail.html", "snooze.html"})
        self.assertEqual({name: kinds for name, kinds in found.items() if set(kinds) != {"link solo"}}, {})

    def test_a_link_in_the_middle_of_a_sentence_is_not_alone(self):
        self.assertIsNone(self.ALONE.search('<p class="note">Antes. <a class="link" href="#">Registrar</a></p>'))
        self.assertIsNone(self.ALONE.search('<p><a class="link" href="#">Registrar</a> después.</p>'))


class ActionBarOverACardTests(SimpleTestCase):
    def test_nothing_shows_between_the_action_bar_and_the_tab_bar(self):
        # §4.5 leaves 8 px between them: with cards under them, a row cut by the bar showed through. Fixed, and not under the bar:
        # where the bar stays in the flow, at the end of its parent, it would paint over what comes after it, and that could no longer be reached.
        fill = contrast.declared(stylesheet(), ".actionbar::after")
        self.assertEqual((fill.get("position"), fill.get("bottom"), fill.get("background")), ("fixed", "0", "var(--bg)"))
        self.assertEqual(fill.get("height"), "calc(var(--nav-space) + 9px)")  # 1 px under the bar: no hairline where the two meet.
        self.assertEqual(fill.get("z-index"), "-1")  # Over the page, as all of the bar, and behind its own buttons.

    def test_the_band_covers_the_shadow_of_the_card_too(self):
        # As wide as a card, its shadow stayed at each side of the band, two thin lines down to the tab bar. The buttons stay where they were.
        # Only the bar right in the page, the one with cards above it: in a form it would stick out of the form.
        css = stylesheet()
        bar = contrast.declared(css, ".page > .actionbar")
        self.assertEqual((bar.get("margin-inline"), bar.get("padding-inline")), ("calc(-1 * var(--s4))", "var(--s4)"))
        self.assertNotIn("margin-inline", contrast.declared(css, ".actionbar"))

    def test_it_stays_under_the_tab_bar(self):
        css = stylesheet()
        # It belongs to the action bar's stacking context: below it the page, above it what is above the bar.
        self.assertEqual(contrast.declared(css, ".actionbar").get("z-index"), "2")
        self.assertEqual(contrast.declared(css, ".tabbar").get("z-index"), "5")

    def test_on_a_very_low_view_it_goes_with_the_sticky_bar(self):
        low = [rule for rule in contrast.rules(stylesheet()) if any("max-height" in condition for condition in rule.conditions)]
        self.assertEqual([dict(contrast.declarations(rule.body)).get("display") for rule in low if rule.selector == ".actionbar::after"], ["none"])


class DeclaredRoomOfABikeHeaderTests(SimpleTestCase):
    """The declarations that make room in a bike's header. Only those: it reads rules, not the cascade, so a padding added by another rule passes here.
    F3b's acceptance, the first row of «Requiere atención» above the action bar at 390×844, is measured in a browser (spec F3b, `getBoundingClientRect` by CDP)."""

    def test_the_photo_link_takes_a_finger_but_less_room_than_one(self):
        # With 44 px of room, a row of 110,7 px (Gravel, 390×844) ended 16,4 px under the top of the bar.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".link.solo").get("min-height"), "44px")
        link = contrast.declared(css, ".bike-hero .link.solo")
        self.assertEqual(link.get("margin-block"), "-6px")
        self.assertEqual(link.get("position"), "relative", "Over the chip after it: those 6 px stay the link's.")

    def test_the_cards_of_a_bike_stand_as_near_as_a_card_and_the_next(self):
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".page:has(> .split)").get("gap"), "var(--s3)")
        self.assertEqual(contrast.declared(css, ".page .card + .card").get("margin-top"), "var(--s3)")


class ActionBarOnALowViewTests(SimpleTestCase):
    def test_on_a_phone_on_its_side_the_action_bar_stays_in_the_flow(self):
        # At 844x390 the three bars took 223 px of the 390, and left 167 of content: a bike showed its header and nothing else.
        rules = [rule for rule in contrast.rules(stylesheet()) if rule.selector == ".actionbar" and dict(contrast.declarations(rule.body)).get("position") == "static"]
        self.assertEqual(len(rules), 1)
        heights = [int(found) for condition in rules[0].conditions for found in re.findall(r"max-height:\s*(\d+)px", condition)]
        self.assertEqual(len(heights), 1, rules[0].conditions)
        self.assertGreaterEqual(heights[0], 390)
        self.assertLess(heights[0], 640, "a phone held upright keeps the bar at hand")


class ControlsAtHandTests(SimpleTestCase):
    def test_a_button_that_reads_as_a_link_takes_a_finger(self):
        # «Eliminar foto» and «Vaciar» measured 36 px where every other control gives 44.
        self.assertEqual(contrast.declared(stylesheet(), ".link-btn").get("min-height"), "44px")

    def test_no_rule_makes_an_icon_button_smaller_than_a_finger(self):
        # The X of the install hint measured 36×36, the only control under 44 px among those not inside a sentence.
        small = [(rule.selector, prop, value) for rule in contrast.rules(stylesheet()) if ".icon-btn" in rule.selector
                 for prop, value in contrast.declarations(rule.body) if prop in ("width", "height", "min-width", "min-height") and value.endswith("px") and float(value[:-2]) < 44]
        self.assertEqual(small, [])


class FiltersInsideACardTests(SimpleTestCase):
    def test_a_filter_not_chosen_shows_inside_a_card(self):
        # §4.2 made them for the page's background: --surface on a card's --surface is 1:1, and in light its border is transparent too.
        css = stylesheet()
        pill = contrast.declared(css, ".panel .chips .chip-link:not(.on)")
        self.assertEqual((pill.get("background"), pill.get("box-shadow")), ("var(--surface-2)", "none"))
        self.assertEqual(contrast.declared(css, ".chips .chip-link.on").get("background"), "var(--primary)")


class WhatUnfoldsSaysSoTests(SimpleTestCase):
    def test_a_chevron_says_that_it_opens_and_that_it_is_open(self):
        # `display: flex` on a summary takes away its marker: «Informe detallado» read as a link, the same open and closed.
        css = stylesheet()
        chevron = contrast.declared(css, ".page details:not(.zone) > summary::before")
        self.assertEqual((chevron.get("content"), chevron.get("flex")), ('""', "none"))
        self.assertEqual((chevron.get("border-right"), chevron.get("border-bottom")), ("2px solid", "2px solid"))
        closed, opened = chevron.get("transform"), contrast.declared(css, ".page details:not(.zone)[open] > summary::before").get("transform")
        self.assertTrue(closed and opened)
        self.assertNotEqual(closed, opened)

    def test_inside_what_unfolds_the_blocks_keep_their_distance(self):
        # In the detail of a piece, «Categoría», «Montar» and «Lecturas de uso» stood 0 px apart.
        self.assertEqual(contrast.declared(stylesheet(), "details.more:has(> .actions) > * + *").get("margin-top"), "var(--s3)")

    def test_the_details_of_a_bike_keep_their_distance_with_no_row_of_actions(self):
        # garage-047 F14 took «Retirar» out to «Más acciones»: with no `.actions` left, the summary, the data, the heading and its
        # note of a bike's details measured 0 px apart (CDP, 320 and 390 px). Its data list, the one a piece has too, keeps them apart;
        # with `.page`, also before its first period, a `.card` whose `margin: 0` (`.page .card`) a selector without a class lost to.
        self.assertEqual(contrast.declared(stylesheet(), ".page details.more:has(> dl) > * + *").get("margin-top"), "var(--s3)")


class TitlesOfARowTests(SimpleTestCase):
    NAMES = (".entry-name.bike-name", ".entry-name.ride-name")

    @staticmethod
    def face(css, selector):
        """Weight, size, line height and family, written in one `font` or in its longhands: the same type either way."""
        rule = contrast.declared(css, selector)
        if "font" in rule:
            weight, measure, family = rule["font"].split(None, 2)
            return (weight, *measure.split("/"), family)
        return tuple(rule.get(prop) for prop in ("font-weight", "font-size", "line-height", "font-family"))

    def test_the_names_of_bikes_and_rides_go_in_the_face_of_the_titles(self):
        # §3.1: --font-display for «títulos, nombres de bici»; the mockup, 19 px, in 700 for a bike and in 600 for a ride.
        css = stylesheet()
        self.assertEqual(self.face(css, self.NAMES[0]), ("700", "19px", "1.2", "var(--font-display)"))
        self.assertEqual(self.face(css, self.NAMES[1]), ("600", "19px", "1.25", "var(--font-display)"))

    def test_no_other_rule_decides_the_face_of_those_names(self):
        # The check above reads one selector: a later rule naming them would change the type with the test still green.
        type_properties = {"font", "font-family", "font-size", "font-weight", "line-height"}
        others = [rule.selector for rule in contrast.rules(stylesheet()) if re.search(r"\.(bike|ride)-name\b", rule.selector)
                  and rule.selector not in self.NAMES and type_properties & set(dict(contrast.declarations(rule.body)))]
        self.assertEqual(others, [])


class ScreenTitleScaleTests(SimpleTestCase):
    def test_from_640_px_every_screen_title_takes_the_step_of_the_mockup(self):
        # README, «Título de pantalla 30/33, 34/37 desde 640 px», on `.head h1`, `.hero-card h1` and `.piece-hero h1` alike.
        sized = [rule for rule in contrast.rules(stylesheet()) if re.search(r"\bh1\b", rule.selector) and "font-size" in dict(contrast.declarations(rule.body))]
        stepped = [rule for rule in sized if any("min-width: 640px" in condition for condition in rule.conditions)]
        self.assertEqual([(rule.selector, dict(contrast.declarations(rule.body))["font-size"]) for rule in stepped], [(".page h1", "34px")])
        # As specific as `.hero h1` and `.piece-hero h1`: it wins over them only by coming after them.
        self.assertEqual(sized[-1], stepped[0])


class DottedTrackTests(SimpleTestCase):
    def assert_closes_on_whole_dashes(self, template, selector, radius):
        # §4.1, «punteada»: if the length of the track is not a whole number of periods, two dashes meet at 3 o'clock (2π·22 / 8 = 17,28 periods).
        source = (Path(finders.find("garage/garage.css")).parents[2] / "templates/garage" / template).read_text(encoding="utf-8")
        track = re.search(r'<circle class="trk"[^>]*>', source).group(0)
        declared = re.search(r'pathLength="(\d+)"', track)
        self.assertIsNotNone(declared, track)
        dash, gap = map(float, contrast.declared(stylesheet(), selector)["stroke-dasharray"].split())
        length = float(declared.group(1))
        self.assertEqual((length / (dash + gap)) % 1, 0, (length, dash, gap))
        perimeter = 2 * math.pi * radius
        self.assertLess(abs(length - perimeter) / perimeter, .03, "A rounding of the real length, or the dashes change size.")

    def test_the_dotted_ring_of_a_row_has_no_seam(self):
        self.assert_closes_on_whole_dashes("_ring.html", ".st-nodata .ring .trk", 22)

    def test_the_dotted_gauge_of_a_piece_has_no_seam(self):
        self.assert_closes_on_whole_dashes("item_detail.html", ".st-nodata .gauge .trk", 62)


class StravaButtonsTests(SimpleTestCase):
    def test_the_quiet_buttons_of_a_card_are_as_wide_as_their_text(self):
        # In a grid, «Importar histórico» took the whole card and weighed more than «Sincronizar ahora».
        self.assertEqual(contrast.declared(stylesheet(), ".sec.card > .form > .btn.ghost").get("justify-self"), "start")


class FocusClearOfTheBarTests(SimpleTestCase):
    def test_the_room_for_the_tab_bar_goes_only_where_the_bar_goes(self):
        # Spec §4.5: 16 px from 1000 px, with the sidebar of F4a. With the bar still floating there, Tab left 89 of 379 elements under it at 1280x800.
        wide = [rule for rule in contrast.rules(stylesheet()) if any("min-width" in condition for condition in rule.conditions)]
        lowered = {rule.conditions for rule in wide if "scroll-padding-bottom" in dict(contrast.declarations(rule.body))}
        moved = {rule.conditions for rule in wide if rule.selector == ".tabbar" and "top" in dict(contrast.declarations(rule.body))}
        self.assertEqual(lowered - moved, set())

    def test_on_a_very_low_view_the_action_bar_stays_in_the_flow(self):
        # 1280x800 at 400 % is 320x200: the three bars took 223 px, and Tab left all it reached in a form out of sight.
        low = [rule for rule in contrast.rules(stylesheet()) if any("max-height" in condition for condition in rule.conditions)]
        self.assertEqual([dict(contrast.declarations(rule.body)).get("position") for rule in low if rule.selector == ".actionbar"], ["static"])
        # And what scrolls into view no longer leaves it room: 64 px above and 186 below are more than the 200 there are.
        self.assertEqual({rule.selector for rule in low if "scroll-padding-bottom" in dict(contrast.declarations(rule.body))}, {"html, html:has(.actionbar, .fab)"})


class SidebarTests(SimpleTestCase):
    def wide(self, selector):
        """What the rules from the width of the sidebar declare for `selector`, alone or in a list."""
        found = {}
        for rule in contrast.rules(stylesheet()):
            if rule.conditions == ("@media (min-width: 1000px)",) and selector in (" ".join(part.split()) for part in rule.selector.split(",")):
                found.update(contrast.declarations(rule.body))
        return found

    def test_the_brand_shows_only_where_the_bar_is_a_sidebar(self):
        # D13: on a phone the bar floats, with five tabs and no room for a name.
        self.assertEqual(contrast.declared(stylesheet(), ".brand").get("display"), "none")
        self.assertNotIn(self.wide(".brand").get("display", "none"), ("none", "contents"))

    def test_the_page_starts_where_the_sidebar_ends(self):
        # D13 and §4.9, 248 px. With any difference the start of every title goes under the bar, or a strip of nothing opens beside it.
        self.assertEqual(self.wide(".tabbar").get("width"), "248px")
        self.assertEqual(self.wide("body.has-tabbar").get("padding-left"), self.wide(".tabbar")["width"])


class ColumnsTests(SimpleTestCase):
    """Spec F4b: the Garage in two columns from 640 px and a bike from 1000 px; under that the wrappers must not be noticed.
    What the columns look like is checked in a browser; here, what would break them without anyone seeing it in a single capture."""

    def conditions(self, selector, prop):
        """The media conditions of the rules that declare `prop` for exactly `selector`, alone or in a list."""
        return [rule.conditions for rule in contrast.rules(stylesheet())
                if selector in (" ".join(part.split()) for part in rule.selector.split(",")) and prop in dict(contrast.declarations(rule.body))]

    def test_the_garage_is_in_two_columns_from_640_px(self):
        self.assertEqual(self.conditions(".cols", "grid-template-columns"), [("@media (min-width: 640px)",)])

    def test_a_bike_is_in_two_columns_from_1000_px(self):
        self.assertEqual(self.conditions(".split", "grid-template-columns"), [("@media (min-width: 1000px)",)])

    def test_on_a_phone_the_cards_stand_as_far_apart_as_before(self):
        # The page's gap no longer reaches what is inside the wrappers: without these the sections of a phone would touch, or part.
        css = stylesheet()
        self.assertEqual(contrast.declared(css, ".cols").get("gap"), contrast.declared(css, ".page").get("gap"))
        for wrapper in (".split", ".main-col"):
            self.assertEqual(contrast.declared(css, wrapper).get("gap"), "var(--s3)", wrapper)

    def test_a_card_in_a_column_has_only_the_gap_above_it(self):
        # `.page .card + .card` is for cards that have no gap; in a column it would add to it, and push down the second column.
        css = stylesheet()
        for selector in (".cols > .card + .card", ".main-col > .card + .card"):
            self.assertEqual(contrast.declared(css, selector).get("margin-top"), "0", selector)

    def test_nothing_wide_stretches_a_column(self):
        css = stylesheet()
        for selector in (".cols > *", ".split > *", ".main-col > *"):
            self.assertEqual(contrast.declared(css, selector).get("min-width"), "0", selector)

    def test_nothing_is_moved_out_of_the_reading_order(self):
        # The focus and a screen reader follow the document: a column painted before it would be read after.
        for rule in contrast.rules(stylesheet()):
            if re.search(r"\.(?:cols|split|aside|main-col)\b", rule.selector):
                self.assertNotIn("order", dict(contrast.declarations(rule.body)), rule.selector)

    def test_the_header_of_a_bike_stays_only_beside_the_rest(self):
        # In one column, a header that stays in place would cover what scrolls under it.
        for conditions in self.conditions(".split > .aside", "position"):
            self.assertIn("min-width: 1000px", " ".join(conditions))

    def test_the_header_stays_level_with_the_column_beside_it(self):
        # Where it starts on the page: the top bar, its 1 px of border and the top of the page, 69 px in a browser. Less and it goes under the bar; more and at rest it stands lower than the first card at its side (7 px with the mockup's 76).
        css = stylesheet()
        all_rules = contrast.rules(css)
        bar = int(contrast.declared(css, ".appbar-row")["height"].removesuffix("px"))
        border = int(contrast.declared(css, ".appbar")["border-bottom"].split()[0].removesuffix("px"))
        page = [dict(contrast.declarations(rule.body))["padding-top"] for rule in all_rules if rule.selector == ".page" and rule.conditions == ("@media (min-width: 900px)",)]
        tops = [dict(contrast.declarations(rule.body))["top"] for rule in all_rules if rule.selector == ".split > .aside" and "top" in dict(contrast.declarations(rule.body))]
        self.assertEqual(len(tops), 1)
        self.assertEqual(int(re.search(r"(\d+)px", tops[0]).group(1)), bar + border + int(page[0].removesuffix("px")))

    def test_three_cards_leave_no_hole_in_two_columns(self):
        # Beside the third card there was nothing. Only with two columns: with one, the span would open an empty row.
        self.assertEqual(self.conditions(".cols > :first-child:nth-last-child(3)", "grid-row"), [("@media (min-width: 640px)",)])

    def narrow(self, condition, fragment):
        return {" ".join(rule.selector.split()): dict(contrast.declarations(rule.body))
                for rule in contrast.rules(stylesheet()) if rule.conditions == (condition,) and fragment in rule.selector}

    def test_a_column_only_measures_where_it_is_one(self):
        self.assertEqual(self.conditions(".cols > *", "container"), [("@media (min-width: 640px)",)])
        self.assertEqual(self.conditions(".main-col", "container"), [("@media (min-width: 1000px)",)])

    def test_a_row_in_a_column_is_laid_out_as_on_a_phone_with_the_same_room(self):
        # At 768 px a column leaves a row what a phone of 389 px does (32 px of page and 34 of card): the chip broke in two lines, and in three at 640 px, its icon alone on the first.
        phone = self.narrow("@media (max-width: 389px)", ".entry:has(> .big):has(.entry-sub > .chip)")
        self.assertEqual(len(phone), 7)
        self.assertEqual(self.narrow("@container col (max-width: 323px)", ".entry:has(> .big):has(.entry-sub > .chip)"), phone)

    def test_the_caption_of_a_figure_too(self):
        phone = self.narrow("@media (max-width: 439px)", ".big small")
        self.assertEqual(len(phone), 1)
        self.assertEqual(self.narrow("@container col (max-width: 373px)", ".big small"), phone)

    def test_four_figures_take_two_rows_in_a_narrow_main_column(self):
        # From 480 px, on the page, each has its room. At 1000 px the main column gives it 66 px: «↑ 27.216» went on to two lines. Below the same 448 px of room.
        figures = self.narrow("@container main (max-width: 447px)", ".stats.four")
        self.assertEqual(figures, {".main-col .stats.four": {"grid-template-columns": "repeat(2, minmax(0, 1fr))"}})


class OtherOriginPatternTests(SimpleTestCase):
    def test_it_catches_every_way_of_naming_another_origin(self):
        for css in ("a{background:url(https://x.test/a.png)}", "@import 'http://x.test/a.css';",
                    "@font-face{src:url(//x.test/f.woff2)}", 'a{background:url("HTTPS://x.test/a.png")}'):
            with self.subTest(css=css):
                self.assertTrue(OTHER_ORIGIN.search(css))

    def test_a_path_on_this_origin_is_fine(self):
        self.assertIsNone(OTHER_ORIGIN.search("@font-face{src:url(/static/garage/fonts/f.woff2)}"))


class BusyStateTests(SimpleTestCase):
    """garage-047 F04: «Guardando…» marks the button that sent a form; it never disables it."""

    def test_the_busy_state_never_disables_the_submitter(self):
        # A button disabled while its form is sent no longer sends its own name and value (the snooze shortcuts need theirs).
        with open(finders.find("garage/garage.js"), encoding="utf-8") as script:
            source = script.read()
        self.assertNotRegex(source, r"\.disabled\s*=(?!=)")
        self.assertNotRegex(source, r"(?:set|toggle)Attribute\(\s*['\"]disabled['\"]")
