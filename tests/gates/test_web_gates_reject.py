# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from tests.gates.client_copy import FRONTEND, ClientCopy

pytestmark = [pytest.mark.gate]

SOURCE = Path("src")


def test_a_class_handed_to_a_component_with_a_scoped_rule_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureHandedClass.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Badge from '$lib/components/common/Badge.svelte';\n"
        "</script>\n\n"
        '<Badge class="handed-to-a-component" state="done" />\n\n'
        "<style>\n"
        "\t.handed-to-a-component {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_handed_class.js")

    assert answer.returncode == 1, "the gate passed a scoped rule that reaches nothing"
    assert "handed-to-a-component" in answer.stderr


def test_the_same_class_on_a_plain_element_too_is_not_reported(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureBothForms.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Badge from '$lib/components/common/Badge.svelte';\n"
        "</script>\n\n"
        '<Badge class="on-both-forms" state="done" />\n'
        '<span class="on-both-forms">and on a plain element</span>\n\n'
        "<style>\n"
        "\t.on-both-forms {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_handed_class.js")

    assert "on-both-forms" not in answer.stderr, (
        "a class that is also on a plain element was reported; the scoped rule reaches that element"
    )


def test_a_class_in_the_markup_with_no_rule_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureUnstyled.svelte"
    body = (
        '<div class="dressed"><span class="never-dressed-anywhere">x</span></div>\n\n'
        "<style>\n"
        "\t.dressed {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_styled.js")

    assert answer.returncode == 1, "the gate passed a class with no rule anywhere in the file"
    assert "never-dressed-anywhere" in answer.stderr


def test_a_control_labelled_with_a_word_from_inside_the_machinery_is_caught(
    client: ClientCopy,
) -> None:
    plant = SOURCE / "routes" / "GateFixtureVocab.svelte"
    body = (
        '<script lang="ts">\n'
        "\timport Button from '$lib/components/common/Button.svelte';\n"
        "</script>\n\n"
        "<Button>Settle it</Button>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_vocabulary.js")

    assert answer.returncode == 1, "the gate passed a label the vocabulary refuses"
    assert "GateFixtureVocab" in answer.stderr


def test_a_sentence_a_person_would_contract_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureContraction.svelte"
    body = "<p>Sift cannot reach that folder.</p>\n"

    with client.planted(plant, body):
        answer = client.run("check_vocabulary.js")

    assert answer.returncode == 1, "the gate passed a sentence that says cannot"
    assert "GateFixtureContraction" in answer.stderr
    assert "can't" in answer.stderr


def test_a_date_written_by_hand_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureOwnDate.svelte"
    body = (
        '<script lang="ts">\n'
        "\tconst when = new Date(0).toLocaleDateString();\n"
        "\tconst ago = `${3}m ago`;\n"
        "</script>\n\n"
        "<p>{when} {ago}</p>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_time_format.js")

    assert answer.returncode == 1, "the gate passed a date written by hand"
    assert "GateFixtureOwnDate" in answer.stderr


def test_a_screen_that_scrolls_itself_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureOwnScroll.svelte"
    body = (
        '<div class="own-scroll">x</div>\n\n'
        "<style>\n"
        "\t.own-scroll {\n"
        "\t\toverflow-y: auto;\n"
        "\t}\n"
        "\t.own-scroll:hover { overflow-x: scroll; }\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_scrollbar.js")

    assert answer.returncode == 1, "the gate passed a screen painting its own scrollbar"
    assert "GateFixtureOwnScroll" in answer.stderr


def test_a_shared_component_with_no_reason_and_no_gallery_entry_is_caught(
    client: ClientCopy,
) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureBitsFirst.svelte"
    body = "<div>a primitive that says nothing about why it is not from the library</div>\n"

    with client.planted(plant, body):
        answer = client.run("check_bits_first.js")

    assert answer.returncode == 1, "the gate passed a primitive with no written judgement"
    assert "GateFixtureBitsFirst" in answer.stderr
    assert "neither use bits-ui nor say why not" in answer.stderr


def test_a_global_rule_with_nothing_of_its_own_in_front_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureLooseGlobal.svelte"
    body = (
        "<div class='mine'>a panel of my own</div>\n\n"
        "<style>\n"
        "\t:global(.scroll-root) {\n"
        "\t\tmax-block-size: 60vh;\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_anchored_globals.js")

    assert answer.returncode == 1, "the gate passed a global rule that reaches every screen"
    assert "scroll-root" in answer.stderr


def test_a_global_rule_anchored_by_this_file_is_not_reported(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureAnchoredGlobal.svelte"
    body = (
        "<div class='capped'>bounded</div>\n"
        "<button class='gate-fixture-own'>and a button of my own</button>\n\n"
        "<style>\n"
        "\t/* Bounded by a class this file writes. */\n"
        "\t.capped :global(.scroll-root) {\n"
        "\t\tmax-block-size: 60vh;\n"
        "\t}\n"
        "\n"
        "\t/* Bounded by the second half of its own first compound, a class no other file writes. */\n"
        "\t:global(.btn.gate-fixture-own) {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_anchored_globals.js")

    assert "GateFixtureAnchoredGlobal" not in answer.stderr, (
        "a global rule bounded by this file's own class was reported"
    )


def test_a_second_copy_of_a_file_s_facts_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureSecondFacts.svelte"
    body = (
        "<script lang='ts'>\n"
        "\tconst units = ['B', 'KB', 'MB', 'GB', 'TB'];\n"
        "\tconst named: Record<string, string> = { h264: 'H.264' };\n"
        "</script>\n\n"
        "<p class='mine'>{units[0]}{named.h264}</p>\n\n"
        "<style>\n"
        "\t.mine {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_facts_definition.js")

    assert answer.returncode == 1, "the gate passed a second copy of a file's facts"
    assert "GateFixtureSecondFacts" in answer.stderr
    assert "a ladder of byte units" in answer.stderr
    assert "a table of encoder names" in answer.stderr


def test_a_test_naming_what_a_panel_should_read_is_not_reported(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "GateFixtureFactsExpectation.test.ts"
    body = (
        "import { expect, it } from 'vitest';\n"
        "import { codec, size } from '$lib/library/facts';\n\n"
        "it('says what a panel should read', () => {\n"
        "\texpect(codec('h264')).toBe('H.264');\n"
        "\texpect(size(6_000_000_000)).toBe('6.0 GB');\n"
        "});\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_facts_definition.js")

    assert answer.returncode == 0, "a test naming the expected output was reported as a second copy"


def test_a_second_copy_of_a_schema_the_server_already_has_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureSecondSchema.svelte"
    body = (
        "<script lang='ts'>\n"
        "\tinterface Shelf {\n"
        "\t\tid: string;\n"
        "\t\tname: string;\n"
        "\t\titem_count: number;\n"
        "\t\tcover_asset_id: string | null;\n"
        "\t}\n"
        "\tlet shelf: Shelf | null = null;\n"
        "</script>\n\n"
        "<p>{shelf?.name}</p>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_server_type.js")

    assert answer.returncode == 1, "the gate passed a hand-written copy of a schema"
    assert "GateFixtureSecondSchema" in answer.stderr
    assert "CollectionSummary" in answer.stderr


def test_a_reply_described_where_it_is_asked_for_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureInlineReply.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport { api } from '$lib/api/client';\n"
        "\tasync function ask() {\n"
        "\t\treturn await api.get<{ counted: number }>('/tags');\n"
        "\t}\n"
        "</script>\n\n"
        "<button onclick={() => void ask()}>ask</button>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_server_type.js")

    assert answer.returncode == 1, "the gate passed a reply described inline at the call"
    assert "GateFixtureInlineReply" in answer.stderr
    assert "counted" in answer.stderr


def test_a_narrower_slice_taken_from_the_schema_is_not_reported(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureNarrowSlice.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport type { components } from '$lib/api/schema';\n"
        "\ttype Shelf = Pick<\n"
        "\t\tcomponents['schemas']['CollectionSummary'],\n"
        "\t\t'id' | 'name' | 'item_count' | 'cover_asset_id'\n"
        "\t>;\n"
        "\tlet shelf: Shelf | null = null;\n"
        "</script>\n\n"
        "<p>{shelf?.name}</p>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_server_type.js")

    assert "GateFixtureNarrowSlice" not in answer.stderr, (
        "a `Pick<>` of the generated schema was reported as a second copy of it"
    )


def test_a_hover_state_with_nothing_animating_it_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureHoverSnap.svelte"
    body = (
        '<button class="gate-fixture-snap">Press</button>\n\n'
        "<style>\n"
        "\t.gate-fixture-snap:hover {\n"
        "\t\tbackground: var(--sift-surface-3);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_hover_answers.js")

    assert answer.returncode == 1, "the gate passed a hover state with nothing animating it"
    assert "GateFixtureHoverSnap" in answer.stderr


def test_a_hover_that_changes_the_ink_alone_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureHoverInk.svelte"
    body = (
        '<button class="gate-fixture-ink">Press</button>\n\n'
        "<style>\n"
        "\t.gate-fixture-ink {\n"
        "\t\ttransition: color var(--dur-instant) var(--ease);\n"
        "\t}\n"
        "\t.gate-fixture-ink:hover {\n"
        "\t\tcolor: var(--sift-ink);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_hover_answers.js")

    assert answer.returncode == 1, "the gate passed a hover that changes the ink and nothing else"
    assert "GateFixtureHoverInk" in answer.stderr


def test_a_screen_dressing_a_text_field_of_its_own_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureOwnField.svelte"
    body = (
        '<input class="gate-fixture-field" />\n\n'
        "<style>\n"
        "\tinput.gate-fixture-field {\n"
        "\t\tblock-size: 36px;\n"
        "\t\tborder: 1px solid var(--sift-line);\n"
        "\t\tborder-radius: var(--radius-md);\n"
        "\t}\n"
        "</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_one_field.js")

    assert answer.returncode == 1, "the gate passed a screen dressing a field of its own"
    assert "GateFixtureOwnField" in answer.stderr


def test_a_control_inside_a_tooltip_detail_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureTooltipDetail.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Tooltip from '$lib/components/common/Tooltip.svelte';\n"
        "</script>\n\n"
        '<Tooltip label="What this keeps">\n'
        "\t{#snippet detail()}\n"
        '\t\t<button type="button">Clear it</button>\n'
        "\t{/snippet}\n"
        '\t<span aria-label="What this keeps">x</span>\n'
        "</Tooltip>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_tooltip_is_the_name.js")

    assert answer.returncode == 1, "the gate passed a control drawn inside a tooltip"
    assert "GateFixtureTooltipDetail" in answer.stderr


def test_a_tooltip_detail_that_only_describes_is_not_reported(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureTooltipPlainDetail.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Tooltip from '$lib/components/common/Tooltip.svelte';\n"
        "</script>\n\n"
        '<Tooltip label="What this keeps">\n'
        "\t{#snippet detail()}\n"
        '\t\t<span class="gate-fixture-note">tags: beach</span>\n'
        "\t{/snippet}\n"
        '\t<span aria-label="What this keeps">x</span>\n'
        "</Tooltip>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_tooltip_is_the_name.js")

    assert answer.returncode == 0, (
        "the gate reported a detail snippet that only describes:\n" + answer.stderr
    )


def test_a_primitive_that_does_not_declare_itself_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureUndeclared.svelte"
    body = (
        "<script lang='ts'>\n"
        "\t/* WHY NOT BITS-UI: a fixture. */\n"
        "</script>\n\n"
        "<span>a primitive that says nothing about itself</span>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_design_entries.js")

    assert answer.returncode == 1, "the gate passed a primitive with no design declaration"
    assert "GateFixtureUndeclared" in answer.stderr
    assert "no design declaration" in answer.stderr


def test_two_primitives_claiming_one_role_are_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureSecondChip.svelte"
    body = (
        "<script lang='ts' module>\n"
        "\timport type { DesignEntry } from '$lib/design/entry';\n\n"
        "\texport const design = {\n"
        "\t\tname: 'GateFixtureSecondChip',\n"
        "\t\tcategory: 'primitive',\n"
        "\t\trole: 'A small labeled pill or square: a filter token, a tag, a count, a mark',\n"
        "\t\tbasis: 'own',\n"
        "\t\tstates: ['default']\n"
        "\t} satisfies DesignEntry;\n"
        "</script>\n\n"
        "<script lang='ts'>\n"
        "\t/* WHY NOT BITS-UI: a fixture. */\n"
        "</script>\n\n"
        "<span>a second chip</span>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_design_entries.js")

    assert answer.returncode == 1, "the gate passed a second primitive with the first one's role"
    assert "GateFixtureSecondChip" in answer.stderr
    assert "both claim the role" in answer.stderr


def test_a_basis_naming_a_library_part_the_file_does_not_import_is_caught(
    client: ClientCopy,
) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureFalseBasis.svelte"
    body = (
        "<script lang='ts' module>\n"
        "\timport type { DesignEntry } from '$lib/design/entry';\n\n"
        "\texport const design = {\n"
        "\t\tname: 'GateFixtureFalseBasis',\n"
        "\t\tcategory: 'control',\n"
        "\t\trole: 'a fixture that claims a library it does not use',\n"
        "\t\tbasis: 'bits-ui:Select'\n"
        "\t} satisfies DesignEntry;\n"
        "</script>\n\n"
        "<span>not a select</span>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_design_entries.js")

    assert answer.returncode == 1, "the gate passed a basis the file's imports contradict"
    assert "does not import Select" in answer.stderr


def test_a_module_that_hands_components_on_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "gate-fixture-index.ts"
    body = (
        "export { default as Chip } from './Chip.svelte';\n"
        "export type { DrawerSide } from './Drawer.svelte';\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_no_component_index.js")

    assert answer.returncode == 1, "the gate passed a module that hands components on"
    assert "gate-fixture-index.ts: hands on 2 component(s)" in answer.stderr


def test_two_styles_of_one_element_with_the_same_weight_are_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureOrder.svelte"
    body = (
        "<script lang=\"ts\">\n\timport Button from './Button.svelte';\n</script>\n\n"
        '<p class="a"><Button icon="add" /></p>\n\n'
        "<style>\n\t.a :global({selector}) {{\n\t\tpadding-inline: var(--space-4);\n\t}}\n</style>\n"
    )

    with client.planted(plant, body.format(selector=".btn")):
        tied = client.run("check_style_order.js")
    with client.planted(plant, body.format(selector="button.btn")):
        decided = client.run("check_style_order.js")

    assert tied.returncode == 1, "the gate passed a padding that the load order decides"
    assert "GateFixtureOrder.svelte  .a .btn" in tied.stderr
    assert "Button.svelte  .btn.icon-only" in tied.stderr
    assert decided.returncode == 0, decided.stderr


def test_a_style_a_later_line_undoes_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureStyle.svelte"
    body = (
        '<p class="a">one</p>\n\n<style>\n\t.a {\n\t\tline-height: 1;\n\t\tfont: var(--text-label);\n\t}\n\n'
        "\t.a {\n\t\tcolor: var(--sift-ink);\n\t}\n</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_style_rules.js")

    assert answer.returncode == 1, "the gate passed a line height that the font beside it undoes"
    assert 'Overridden property "line-height" by shorthand "font"' in answer.stderr
    assert 'Duplicate selector ".a"' in answer.stderr


def test_a_second_mechanism_beside_a_primitive_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureDialog.svelte"
    body = "<dialog open><p>a dialog that is not Modal</p></dialog>\n"

    with client.planted(plant, body):
        answer = client.run("check_design_fence.js")

    assert answer.returncode == 1, "the fence passed a raw <dialog>"
    assert "GateFixtureDialog" in answer.stderr
    assert "site mechanism a primitive already wraps" in answer.stderr


def test_the_library_imported_outside_the_primitives_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureLibrary.svelte"
    body = "<script lang='ts'>\n\timport { Popover } from 'bits-ui';\n\tvoid Popover;\n</script>\n<span>a screen with its own popover</span>\n"

    with client.planted(plant, body):
        answer = client.run("check_design_fence.js")

    assert answer.returncode == 1, "the fence passed bits-ui imported by a screen"
    assert "GateFixtureLibrary" in answer.stderr
    assert "outside lib/components/common" in answer.stderr


def test_a_box_drawn_by_hand_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureBox.svelte"
    body = (
        "<div class='gate-fixture-box'>a box</div>\n"
        "<style>\n\t.gate-fixture-box {\n\t\tpadding: var(--space-3);\n"
        "\t\tborder-radius: var(--radius-lg);\n\t\tbackground: var(--sift-surface-2);\n\t}\n</style>\n"
    )

    import re

    def boxes(answer: subprocess.CompletedProcess[str]) -> int:
        found = re.search(
            r"design-fence\.box: (?:(\d+) of|down to (\d+) from)|\bbox (\d+)",
            answer.stderr + answer.stdout,
        )
        assert found, f"the gate printed no box count:\n{answer.stdout}\n{answer.stderr}"
        return int(next(one for one in found.groups() if one))

    before = boxes(client.run("check_design_fence.js"))
    with client.planted(plant, body):
        answer = client.run("check_design_fence.js")

    assert boxes(answer) == before + 1, "the fence did not count the box drawn by hand"


def test_a_route_that_never_reaches_the_frame_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureUnframed+page.svelte"
    body = "<h1>a page with no frame</h1>\n"

    with client.planted(plant, body):
        answer = client.run("check_design_fence.js")

    assert answer.returncode == 1, "the fence passed an unframed route"
    assert "unframed-routes" in answer.stderr
    assert "GateFixtureUnframed" in answer.stderr


def test_a_dependency_with_no_reason_is_caught(client: ClientCopy) -> None:

    package = Path("package.json")
    manifest = json.loads((client.at / package).read_text(encoding="utf-8"))
    manifest["dependencies"]["gate-fixture-second-library"] = "0.0.0"
    with client.planted(package, json.dumps(manifest, indent="\t") + "\n"):
        answer = client.run("check_dependencies.js")

    assert answer.returncode == 1, "the dependency gate passed a package with no reason"
    assert "gate-fixture-second-library" in answer.stderr


def test_a_hand_rolled_button_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureButton.svelte"
    body = "<button type='button'>a button drawn by hand</button>\n"

    with client.planted(plant, body):
        answer = client.run("check_handrolled.js")

    assert answer.returncode == 1, "the hand-rolled gate passed a bare <button>"
    assert "handrolled.button" in answer.stderr
    assert "GateFixtureButton" in answer.stderr


def test_a_heading_written_by_hand_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureHeading.svelte"

    with client.planted(plant, "<h1>a heading drawn by hand</h1>\n"):
        answer = client.run("check_handrolled.js")

    assert answer.returncode == 1, "the hand-rolled gate passed a bare <h1>"
    assert "handrolled.heading" in answer.stderr
    assert "GateFixtureHeading" in answer.stderr


@pytest.mark.parametrize(
    "picture",
    [
        "<Avatar src={one.cover} name={one.name} />",
        "<img src={thumbUrl({ id: one.id })} alt='' />",
    ],
)
def test_a_list_that_asks_for_every_picture_at_once_is_counted(
    client: ClientCopy, picture: str
) -> None:
    plant = SOURCE / "routes" / "GateFixturePictures.svelte"

    with client.planted(plant, f"{{#each rows as one (one.id)}}\n\t{picture}\n{{/each}}\n"):
        answer = client.run("check_near_pictures.js")

    assert answer.returncode == 1, "the near-pictures gate passed a list asking for them all"
    assert "GateFixturePictures" in answer.stderr


def test_a_list_changed_without_telling_its_reads_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "grid" / "gate-fixture-list.svelte.ts"
    body = (
        "import { Reads } from '$lib/grid/reads';\n\n"
        "export class Listed {\n\titems = $state<string[]>([]);\n\t#reads = new Reads();\n\n"
        "\tasync rename(name: string): Promise<void> {\n\t\tSAID\n"
        "\t\tthis.items = this.items.map(() => name);\n\t}\n}\n"
    )

    with client.planted(plant, body.replace("SAID", "await name;")):
        silent = client.run("check_overtaken_pages.js")
    with client.planted(plant, body.replace("SAID", "this.#reads.wrote();")):
        told = client.run("check_overtaken_pages.js")

    assert silent.returncode == 1, "a list was changed and the page on its way never heard of it"
    assert "gate-fixture-list.svelte.ts:7  rename" in silent.stderr
    assert told.returncode == 0, told.stderr


@pytest.mark.parametrize(
    ("address", "refused"),
    [("/tags/${id}/cover", True), ("/site-options/${id}", False), ("/gate-fixture/${id}", False)],
)
def test_a_second_writer_of_a_whole_row_is_counted(
    client: ClientCopy, address: str, refused: bool
) -> None:
    plant = SOURCE / "lib" / "grid" / "gate-fixture-writer.ts"
    body = (
        "import { api } from '$lib/api/client';\n\n"
        f"export const write = (id: string) => api.put<void>(`{address}`, {{ body: {{}} }});\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_whole_row_writers.js")

    assert (answer.returncode == 1) is refused, answer.stderr
    assert ("gate-fixture-writer" in answer.stderr) is refused


def test_a_scroller_under_a_cap_with_no_height_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureCapped.svelte"
    body = (
        "<script lang='ts'>\n\timport Scroller from '$lib/components/common/Scroller.svelte';\n</script>\n"
        "<div class='gate-fixture-capped'><Scroller><p>rows</p></Scroller></div>\n"
        "<style>\n\t.gate-fixture-capped {\n\t\tmax-block-size: 20rem;\n\t}\n</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_capped_scroller.js")

    assert answer.returncode == 1, "the capped-scroller gate passed a cap with no height"
    assert "GateFixtureCapped" in answer.stderr


def test_a_padding_shorthand_after_the_chrome_clearing_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureChrome.svelte"
    body = (
        "<div class='gate-fixture-chrome'>under the strip</div>\n"
        "<style>\n\t.gate-fixture-chrome {\n\t\tpadding-block-start: var(--window-chrome);\n"
        "\t\tpadding: var(--space-4);\n\t}\n</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_window_chrome_is_padding.js")

    assert answer.returncode == 1, (
        "the window-chrome gate passed a shorthand that overwrites the clearing"
    )
    assert "GateFixtureChrome" in answer.stderr


def test_a_stylesheet_comment_that_never_closes_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureComment.svelte"
    body = "<div class='gate-fixture-comment'>x</div>\n<style>\n\t.gate-fixture-comment {\n\t\tcolor: var(--sift-ink);\n\t}\n\t/* a comment that never closes\n</style>\n"

    with client.planted(plant, body):
        answer = client.run("check_css_comments.js")

    assert answer.returncode == 1, "the css-comments gate passed an unterminated comment"
    assert "GateFixtureComment" in answer.stderr


def test_a_token_that_does_not_exist_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureToken.svelte"
    body = "<div class='gate-fixture-token'>x</div>\n<style>\n\t.gate-fixture-token {\n\t\tcolor: var(--gate-fixture-does-not-exist);\n\t}\n</style>\n"

    with client.planted(plant, body):
        answer = client.run("check_tokens_exist.js")

    assert answer.returncode == 1, "the tokens gate passed a token nothing defines"
    assert "gate-fixture-does-not-exist" in answer.stderr


def test_a_hex_colour_in_a_component_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureHex.svelte"
    body = "<div class='gate-fixture-hex'>x</div>\n<style>\n\t.gate-fixture-hex {\n\t\tcolor: #123456;\n\t}\n</style>\n"

    with client.planted(plant, body):
        answer = client.run("check_no_hex_literals.js")

    assert answer.returncode == 1, "the hex gate passed a colour written in a component"
    assert "GateFixtureHex" in answer.stderr


def test_a_light_theme_branch_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureLight.svelte"
    body = (
        "<div class='gate-fixture-light'>x</div>\n<style>\n\t@media (prefers-color-scheme: light) {\n"
        "\t\t.gate-fixture-light {\n\t\t\tcolor: var(--sift-ink);\n\t\t}\n\t}\n</style>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_dark_only.js")

    assert answer.returncode == 1, "the dark-only gate passed a light-theme branch"
    assert "GateFixtureLight" in answer.stderr


def test_an_app_wide_key_nobody_declared_is_counted(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureKey.svelte"
    body = (
        "<script lang='ts'>\n\tfunction pressed(event: KeyboardEvent) {\n"
        "\t\tif (event.key === 'q') event.preventDefault();\n\t}\n</script>\n"
        "<svelte:window onkeydown={pressed} />\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_shortcuts.js")

    assert answer.returncode == 1, "the shortcuts gate passed an app-wide key nobody declared"
    assert "shortcuts.undeclared" in answer.stderr or "GateFixtureKey" in answer.stderr


def test_an_effect_that_starts_the_load_it_waits_on_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureLoop.svelte"
    body = (
        "<script lang='ts'>\n\tconst store = $state({ loading: false, load() { this.loading = true; } });\n"
        "\t$effect(() => {\n\t\tif (!store.loading) store.load();\n\t});\n</script>\n<p>x</p>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_effect_load_loop.js")

    assert answer.returncode == 1, "the effect-load-loop gate passed an effect that feeds itself"
    assert "GateFixtureLoop" in answer.stderr


def test_a_private_copy_of_the_step_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureStep.svelte"
    body = "<script lang='ts'>\n\tconst STEP_SECONDS = 7;\n\tvoid STEP_SECONDS;\n</script>\n<p>Back 7 seconds</p>\n"

    with client.planted(plant, body):
        answer = client.run("check_one_step.js")

    assert answer.returncode == 1, "the one-step gate passed a second step size"
    assert "GateFixtureStep" in answer.stderr


def test_a_bare_field_on_a_settings_pane_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "settings-ui" / "GateFixtureBareField.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Field from '$lib/components/common/Field.svelte';\n"
        "</script>\n\n"
        '<Field label="Something">\n'
        "\t{#snippet control({ id })}\n"
        "\t\t<span {id}>a control</span>\n"
        "\t{/snippet}\n"
        "</Field>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_settings_row.js")

    assert answer.returncode == 1, "the settings-row gate passed a stacked field on a pane"
    assert "GateFixtureBareField" in answer.stderr


def test_a_field_inside_a_form_card_is_not_counted(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "settings-ui" / "GateFixtureFormField.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport Field from '$lib/components/common/Field.svelte';\n"
        "\timport FormCard from '$lib/components/common/FormCard.svelte';\n"
        "</script>\n\n"
        '<FormCard title="Add a thing">\n'
        '\t<Field label="Something">\n'
        "\t\t{#snippet control({ id })}\n"
        "\t\t\t<span {id}>a control</span>\n"
        "\t\t{/snippet}\n"
        "\t</Field>\n"
        "</FormCard>\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_settings_row.js")

    assert "GateFixtureFormField" not in answer.stderr, (
        "a field inside a FormCard was counted; a form on a pane is not a row"
    )


def test_an_exemption_for_one_rule_does_not_excuse_another(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureScoped.svelte"
    body = (
        "<script lang='ts'>\n\t/* WHY NOT SHARED: button: a fixture whose surface is the control. */\n</script>\n"
        "<button type='button'>the excused button</button>\n"
        "<input value='a box the exemption does not cover' />\n"
    )

    with client.planted(plant, body):
        answer = client.run("check_handrolled.js")

    assert answer.returncode == 1, "a button exemption excused a raw input"
    assert "handrolled.input" in answer.stderr
    assert "handrolled.button" not in answer.stderr, answer.stderr


def test_an_exemption_that_names_no_rule_is_refused(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureUnnamed.svelte"
    body = "<script lang='ts'>\n\t/* WHY NOT SHARED: the old whole-file spelling. */\n</script>\n<p>x</p>\n"

    with client.planted(plant, body):
        answer = client.run("check_handrolled.js")

    assert answer.returncode == 1, "the gate accepted an exemption that names no rule"
    assert "GateFixtureUnnamed" in answer.stderr
    assert "names no rule" in answer.stderr


def test_a_portal_with_no_aim_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixturePortal.svelte"
    opening = "<script lang='ts'>\n\timport { Popover, Portal } from 'bits-ui';\n</script>\n"
    aimless = opening + "<Portal>x</Portal>\n<Popover.Portal disabled>y</Popover.Portal>\n"
    aimed = (
        opening + "<Portal to={box}>x</Portal>\n<Popover.Portal\n\tto={box}\n>y</Popover.Portal>\n"
    )

    with client.planted(plant, aimless):
        answer = client.run("check_bits_first.js")
    assert answer.returncode == 1, "the gate passed a portal that leaves a filled screen"
    assert "GateFixturePortal.svelte:4" in answer.stderr
    assert "GateFixturePortal.svelte:5" in answer.stderr

    with client.planted(plant, aimed):
        assert "GateFixturePortal" not in client.run("check_bits_first.js").stderr


def _capped(rules: str) -> str:
    return f"<div class='capped'>x</div>\n\n<style>\n{rules}\n</style>\n"


@pytest.mark.parametrize(
    "rules",
    [
        ".capped { max-block-size: 20vh; }",
        ".capped { max-height: 200px; display: grid; }",
        ".other :global(.scroll-root) { max-block-size: 9px; }\n.capped { max-height: 9px; }",
    ],
)
def test_a_capped_box_that_spills_is_caught(client: ClientCopy, rules: str) -> None:
    with client.planted(SOURCE / "routes" / "GateFixtureCapped.svelte", _capped(rules)):
        answer = client.run("check_capped_scroller.js")
    assert answer.returncode == 1, "the gate passed a capped box that says nothing of its overflow"
    assert "GateFixtureCapped.svelte  .capped" in answer.stderr


@pytest.mark.parametrize(
    "rules",
    [
        ".capped { max-block-size: 20vh; overflow: auto; }",
        ".capped { max-block-size: 20vh; grid-template-rows: minmax(0, 1fr); }",
        ".capped { max-block-size: none; }",
        ".capped { max-block-size: 100%; object-fit: contain; }",
        ".capped { max-block-size: 100%; aspect-ratio: 1; }",
        ".capped { max-block-size: 9lh; resize: none; }",
        ".capped :global(.scroll-root) { max-block-size: 20vh; }",
        ".capped :global(.ui-menu) { max-block-size: 20vh; }",
        ".capped img { max-block-size: 20vh; }",
    ],
)
def test_a_capped_box_that_cannot_spill_is_not_reported(client: ClientCopy, rules: str) -> None:
    with client.planted(SOURCE / "routes" / "GateFixtureHeld.svelte", _capped(rules)):
        answer = client.run("check_capped_scroller.js")
    assert "GateFixtureHeld" not in answer.stderr


def test_a_rating_printed_as_a_number_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureRating.svelte"
    handed = (
        "<script lang='ts'>\n\tlet { file, rating } = $props();\n</script>\n"
        "<RatingChip {rating} value={file.rating} onpick={() => (rating > 3 ? 1 : 2)} />\n"
        "{#if file.rating}<p>{file.rating ? 'Rated' : 'Not rated'} {ratingWords(file.rating)}</p>{/if}\n"
    )
    for printed in (
        "{file.rating}",
        "{rating ?? 0}",
        "{`${file.rating} of 5`}",
        "{file.rating / 2}",
    ):
        with client.planted(plant, f"{handed}<p>Rated {printed}</p>\n"):
            answer = client.run("check_handrolled.js")
        assert answer.returncode == 1, f"the gate passed {printed}, a rating out of ten"
        assert "1x  routes/GateFixtureRating.svelte" in answer.stderr

    with client.planted(plant, handed):
        assert "GateFixtureRating" not in client.run("check_handrolled.js").stderr


def test_a_second_strip_of_the_icon_letters_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "components" / "common" / "GateFixtureLetters.test.ts"
    for letters in (r"/[\uE000-\uF8FF]/g", r"/[\u{E000}-\u{F8FF}]/gu"):
        with client.planted(
            plant, f"export const read = (a: string) => a.replace({letters}, '');\n"
        ):
            answer = client.run("check_handrolled.js")
        assert answer.returncode == 1, "the gate passed a second strip of the icon letters"
        assert "GateFixtureLetters" in answer.stderr


def test_a_module_a_component_shadows_is_caught(client: ClientCopy) -> None:
    beside = SOURCE / "routes"
    with (
        client.planted(beside / "GateFixtureShadow.svelte", "<p>x</p>\n"),
        client.planted(beside / "gateFixtureShadow.svelte.ts", "export const a = 1;\n"),
    ):
        answer = client.run("check_case_collisions.js")
    assert answer.returncode == 1, "the gate passed a module a case-blind disk reads as a component"
    assert "gateFixtureShadow.svelte.ts" in answer.stderr


def test_an_each_keyed_on_a_constant_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureKeyed.svelte"
    keyed = "{{#each [1] as one, at ({key})}}<p>{{one}}</p>{{/each}}\n"

    with client.planted(plant, keyed.format(key="one.id ?? 'nameless'")):
        answer = client.run("check_keyed_each_is_unique.js")
    assert answer.returncode == 1, "the gate passed a key two rows can share"
    assert "GateFixtureKeyed" in answer.stderr

    with client.planted(plant, keyed.format(key="`${at}:${one.id ?? 'nameless'}`")):
        assert client.run("check_keyed_each_is_unique.js").returncode == 0


def test_a_rule_only_a_spread_keeps_alive_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "routes" / "GateFixtureSpread.svelte"
    body = (
        "<script lang='ts'>\n\tlet { ...rest } = $props();\n</script>\n"
        '<div class="worn" {...rest}>x</div>\n\n'
        "<style>\n\t.worn {\n\t\tcolor: var(--sift-ink);\n\t}\n"
        "\t.never-written {\n\t\tcolor: var(--sift-ink);\n\t}\n</style>\n"
    )
    with client.planted(plant, body):
        answer = client.run("check_no_dead_css_under_a_spread.js")
    assert answer.returncode == 1, "the gate passed a rule nothing wears"
    assert "GateFixtureSpread.svelte: .never-written" in answer.stderr
    assert "GateFixtureSpread.svelte: .worn" not in answer.stderr


def test_a_build_that_reaches_off_the_machine_is_caught(client: ClientCopy) -> None:
    built = Path("..") / "src" / "sift" / "web" / "index.html"
    nothing = client.run("check_no_external_refs.js")
    assert nothing.returncode == 1, "the gate passed with no build to read"
    assert "nothing to check" in nothing.stderr

    for reaching in (
        '<script src="https://cdn.example/a.js"></script>',
        "<style>@import 'https://cdn.example/a.css';</style>",
        "<p>fonts.googleapis.com</p>",
    ):
        with client.planted(built, f"<html>{reaching}</html>\n"):
            answer = client.run("check_no_external_refs.js")
        assert answer.returncode == 1, f"the gate passed {reaching}"

    with client.planted(built, '<html><script src="/a.js"></script></html>\n'):
        assert client.run("check_no_external_refs.js").returncode == 0


def test_a_line_under_the_last_row_of_a_pane_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "settings-ui" / "GateFixtureLine.svelte"
    drawn = "<div class='row'>x</div>\n\n<style>\n\t{rule} {{\n\t\t{edge}: 1px solid red;\n\t}}\n</style>\n"

    with client.planted(plant, drawn.format(rule=".row", edge="border-block-end")):
        answer = client.run("check_row_lines.js")
    assert answer.returncode == 1, "the gate passed a line no second row stands under"
    assert "GateFixtureLine" in answer.stderr

    with client.planted(plant, drawn.format(rule=".row + .row", edge="border-block-start")):
        assert client.run("check_row_lines.js").returncode == 0


def test_a_setting_read_and_never_followed_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "GateFixtureReads.ts"
    reads = "import {{ {names} }} from '$lib/settings-ui/settings';\nvoid fetchSettingValues;\n"

    with client.planted(plant, reads.format(names="fetchSettingValues")):
        answer = client.run("check_settings_followed.js")
    assert answer.returncode == 1, "the gate passed a screen that is never told of a new setting"
    assert "GateFixtureReads" in answer.stderr

    with client.planted(plant, reads.format(names="fetchSettingValues, onSettingsSaved")):
        assert client.run("check_settings_followed.js").returncode == 0


def test_a_name_on_a_pane_the_search_cannot_find_is_caught(client: ClientCopy) -> None:
    plant = SOURCE / "lib" / "settings-ui" / "GateFixtureUnfound.svelte"
    body = (
        "<script lang='ts'>\n"
        "\timport LabelledRow from '$lib/components/common/LabelledRow.svelte';\n"
        "</script>\n\n"
        '<LabelledRow label="A name no search declares">x</LabelledRow>\n'
    )
    with client.planted(plant, body):
        answer = client.run("check_settings_search_covers_panes.js")
    assert answer.returncode == 1, "the gate passed a setting nobody can search for"
    assert 'GateFixtureUnfound.svelte:5  "A name no search declares"' in answer.stderr


@pytest.mark.parametrize(
    ("license_said", "answers"),
    [("MIT", 0), ("(MIT OR SSPL-1.0)", 0), ("(MIT AND SSPL-1.0)", 1), ("SSPL-1.0", 1), (None, 1)],
)
def test_a_package_whose_license_forbids_it_is_caught(
    tmp_path: Path, license_said: str | None, answers: int
) -> None:
    package = {"name": "gate-fixture", "version": "1.0.0"}
    if license_said:
        package["license"] = license_said
    held = tmp_path / "node_modules" / "gate-fixture"
    held.mkdir(parents=True)
    (held / "package.json").write_text(json.dumps(package), encoding="utf-8")
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "version": "1.0.0", "dependencies": {"gate-fixture": "1.0.0"}}),
        encoding="utf-8",
    )
    (tmp_path / "scripts").mkdir()
    for name in ("check_licenses.js", "spawn-tool.js"):
        body = (FRONTEND / "scripts" / name).read_text(encoding="utf-8")
        (tmp_path / "scripts" / name.replace(".js", ".mjs")).write_text(
            body.replace("./spawn-tool.js", "./spawn-tool.mjs"), encoding="utf-8"
        )
    answer = ClientCopy(tmp_path).run("check_licenses.mjs")
    assert answer.returncode == answers, answer.stderr
    assert ("gate-fixture@1.0.0" in answer.stderr) is bool(answers)


def untested(scripts: dict[str, str], tests: str) -> list[str]:
    parts = {name: set(re.findall(r"\./lib/([\w-]+)\.js", text)) for name, text in scripts.items()}
    used = Counter(part for of_one in parts.values() for part in of_one)
    return [
        name
        for name, of_one in parts.items()
        if name not in tests
        and not any(used[part] == 1 and f"lib/{part}" in tests for part in of_one)
    ]


def test_every_gate_has_a_test_that_names_it() -> None:
    scripts = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((FRONTEND / "scripts").glob("check_*.js"))
    }
    tests = [*Path(__file__).parent.glob("test_*.py"), *(FRONTEND / SOURCE).rglob("*.test.ts")]
    assert len(scripts) > 50 and len(tests) > 500, "the walk found too little to answer"
    missing = untested(scripts, "\n".join(path.read_text(encoding="utf-8") for path in tests))
    assert not missing, (
        "no test names these gates, so nothing shows that they can refuse. Plant the fault each is "
        f"for, in this file, and see it refused: {missing}"
    )


def test_a_gate_no_test_names_is_found() -> None:
    scripts = {
        "check_named.js": "import { a } from './lib/tree.js';",
        "check_by_its_part.js": "import { a } from './lib/own-part.js';",
        "check_forgotten.js": "import { a } from './lib/tree.js';",
    }
    tests = 'client.run("check_named.js")\nimport { a } from "scripts/lib/own-part.js"; lib/tree.js'
    assert untested(scripts, tests) == ["check_forgotten.js"]
