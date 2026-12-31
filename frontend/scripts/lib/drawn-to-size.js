// The lengths a component writes as a number, and the ones that are drawn to size.
//
// `check_design_fence.js` counts a literal length or size where a token could stand. Some are not
// spacing at all: a picture's own height, a drawn handle, where one list starts to scroll. Each of
// those is named in `DRAWN_TO_SIZE` with its reason, and only what is not named is counted.
//
// A name is a file, a selector and the declaration as written, so a changed number is asked about
// again. One name covers one declaration, and a name that meets nothing fails the gate.
// Driven by `src/lib/build/drawn-to-size-gate.test.ts`.

/** @typedef {{ selector: string, declaration: string }} Literal */
/** @typedef {{ where: string, selector: string, sizes: string[], why: string }} Drawn */

/**
 * A token that happens to have the same value is not a reason to use it: a token is right where it
 * NAMES the thing. A width that follows a chip's height moves when somebody changes the chip.
 *
 * @type {readonly Drawn[]}
 */
export const DRAWN_TO_SIZE = [
	{
		where: 'lib/components/AssetModal.svelte',
		selector: '.sheet',
		sizes: ['--sheet-width: min(1125px, 94vw)'],
		why: "the file view's own width: the picture beside its details, and no other sheet is this wide"
	},
	{
		where: 'lib/components/common/Checkbox.svelte',
		selector: '.mark',
		sizes: ['inline-size: 5px', 'block-size: 9px'],
		why: 'the two arms of the drawn tick, a rotated box inside the checkbox'
	},
	{
		where: 'lib/components/common/ContextMenu.svelte',
		selector: ':global(.ui-menu)',
		sizes: ['min-inline-size: 180px'],
		why: 'the narrowest a menu is drawn, so a list of short words is still a list to aim at'
	},
	{
		where: 'lib/components/common/DoorCard.svelte',
		selector: '.card',
		sizes: ['max-width: 380px'],
		why: 'the one card on an otherwise empty screen, a shape of its own'
	},
	{
		where: 'lib/components/common/Empty.svelte',
		selector: '.glyph',
		sizes: ['inline-size: 56px', 'block-size: 56px'],
		why: 'the disc behind the glyph of an empty screen, a drawing and not a control'
	},
	{
		where: 'lib/components/common/PasswordStrength.svelte',
		selector: '.word',
		sizes: ['min-inline-size: 3.5em'],
		why: 'the room of its longest word in its own type, so the bars beside it hold still'
	},
	{
		where: 'lib/components/common/Skeleton.svelte',
		selector: '.text',
		sizes: ['block-size: 0.85em'],
		why: 'stands for a line of words, as a share of the type it stands for'
	},
	{
		where: 'lib/components/common/Skeleton.svelte',
		selector: '.title',
		sizes: ['block-size: 1.4em'],
		why: 'stands for a heading, as a share of the type it stands for'
	},
	{
		where: 'lib/components/common/Switch.svelte',
		selector: ':global(.switch)',
		sizes: ['inline-size: 36px'],
		why: "the switch's drawn track, which its own rule draws larger on a phone; `--control-height` is also 36 and is a height"
	},
	{
		where: 'lib/components/common/Toaster.svelte',
		selector: '.toast',
		sizes: ['max-inline-size: 380px'],
		why: 'the widest a message grows before its words wrap'
	},
	{
		where: 'lib/components/CompressDialog.svelte',
		selector: '.sample video',
		sizes: ['max-height: 14rem'],
		why: 'the tallest a sample plays, so a clip stood on end leaves the answers in view'
	},
	{
		where: 'lib/components/CompressDialog.svelte',
		selector: '.capped-list :global(.scroll-root)',
		sizes: ['max-block-size: 12rem'],
		why: 'where a list of file names starts to scroll inside the dialog'
	},
	{
		where: 'lib/components/edit/ClipPanel.svelte',
		selector: '.head',
		sizes: ['inline-size: 10px'],
		why: 'the playhead drawn on the clip, wide enough to take hold of'
	},
	{
		where: 'lib/components/edit/ClipPanel.svelte',
		selector: '.handle',
		sizes: ['inline-size: 14px'],
		why: "the drawn handle at a clip's end"
	},
	{
		where: 'lib/components/edit/CropStage.svelte',
		selector: '.grip',
		sizes: ['inline-size: 22px', 'block-size: 22px'],
		why: 'the hold on a corner of the crop, drawn small enough not to cover the picture'
	},
	{
		where: 'lib/components/edit/CropStage.svelte',
		selector: '.marquee',
		sizes: ['box-shadow: 0 0 0 9999px var(--sift-crop-veil)'],
		why: 'the veil over everything outside the crop: a spread past any picture, not a shadow'
	},
	{
		where: 'lib/components/EditDialog.svelte',
		selector: '.says',
		sizes: ['min-block-size: 4.5rem'],
		why: 'the room of two wrapped lines, held from the start so the dialog does not jump'
	},
	{
		where: 'lib/components/entity/EntityCard.svelte',
		selector: '.under',
		sizes: ['min-block-size: 18px'],
		why: 'the line the count and the sharing mark share, held at one height on a card with neither'
	},
	{
		where: 'lib/components/entity/PickPicture.svelte',
		selector: '.still',
		sizes: ['inline-size: 320px'],
		why: "the box of the picture being framed, the tile's own, so nothing resizes when a drag starts"
	},
	{
		where: 'lib/components/organize/Thumb.svelte',
		selector: 'img, .stand-in',
		sizes: ['width: 44px', 'height: 44px'],
		why: 'a small square picture; `--touch-target` is also 44 here and grows on a phone, which this does not'
	},
	{
		where: 'lib/components/player/MediaStage.svelte',
		selector: '.stage',
		sizes: ['block-size: var(--stage-height, min(60vh, 520px))'],
		why: 'the height of the picture itself, where its frame states none'
	},
	{
		where: 'lib/components/player/MiniPlayer.svelte',
		selector: '.mini.bar',
		sizes: ['inline-size: min(800px, calc(var(--bar-room) - var(--space-8)))'],
		why: 'the widest the bar across the foot of a page is drawn'
	},
	{
		where: 'lib/components/player/PlayerBar.svelte',
		selector: '.level-pop :global(.level)',
		sizes: ['width: 22px', 'height: 104px'],
		why: 'the volume column: how far the thumb travels, and the column it travels in'
	},
	{
		where: 'lib/components/player/ReplayCurve.svelte',
		selector: '.curve',
		sizes: ['block-size: 26px'],
		why: 'how tall the plotted curve stands over the timeline'
	},
	{
		where: 'lib/components/player/Scrubber.svelte',
		selector: '.timeline',
		sizes: ['min-block-size: 14px'],
		why: 'the band the timeline is drawn in, a little taller than its thumb'
	},
	{
		where: 'lib/components/player/Scrubber.svelte',
		selector: '.marker',
		sizes: ['block-size: 18px'],
		why: "the bracket at a loop's end, drawn past the line on both sides"
	},
	{
		where: 'lib/components/player/StatsPanel.svelte',
		selector: '.stats',
		sizes: ['max-inline-size: min(280px, calc(100% - 2 * var(--space-3)))'],
		why: 'the widest the readings cover of the picture under them'
	},
	{
		where: 'lib/components/player/StillView.svelte',
		selector: '.gone',
		sizes: ['min-block-size: 16rem'],
		why: 'stands where the picture would, at the least height one is given'
	},
	{
		where: 'lib/components/shell/SearchBox.svelte',
		selector: '.search :global(.scroll-root)',
		sizes: ['max-block-size: 76px'],
		why: 'how far the field grows with its filters before they scroll inside it'
	},
	{
		where: 'lib/components/shell/SearchBox.svelte',
		selector: '.search :global(.token)',
		sizes: ['max-inline-size: 220px'],
		why: 'the longest one filter is drawn before its name is cut'
	},
	{
		where: 'lib/components/shell/SearchOverlay.svelte',
		selector: '.box',
		sizes: ['inline-size: min(840px, 100%)'],
		why: "the search on its own sheet, wider than the top bar's `--search-width` on purpose"
	},
	{
		where: 'lib/components/shell/SearchOverlay.svelte',
		selector: '.box',
		sizes: ['font-size: 1.125rem'],
		why: 'the type of that wider field; no step of the type scale is this size'
	},
	{
		where: 'lib/components/shell/TopBar.svelte',
		selector: '.size :global(.steps)',
		sizes: ['inline-size: 96px'],
		why: 'the tile size slider: how far its thumb travels'
	},
	{
		where: 'lib/components/suggestions/FolderSuggestions.svelte',
		selector: '.face img, .vacant',
		sizes: ['width: 56px', 'height: 56px'],
		why: "a person's round picture; `--topbar-height` is also 56 and is a bar"
	},
	{
		where: 'lib/components/suggestions/FolderSuggestions.svelte',
		selector: '.odd.tall :global(.scroll-root)',
		sizes: ['max-block-size: 360px'],
		why: 'where many stills start to scroll, so the answers under them stay in reach'
	},
	{
		where: 'lib/components/theater/LayoutGlyph.svelte',
		selector: '.glyph',
		sizes: ['inline-size: calc(22px * var(--glyph-scale))'],
		why: 'a layout drawn as an icon, in the units of its own drawing'
	},
	{
		where: 'lib/components/theater/LayoutGlyph.svelte',
		selector: '.block',
		sizes: ['border-radius: calc(1px * var(--glyph-scale))'],
		why: 'the corner of one cell in that drawing, in the same units'
	},
	{
		where: 'lib/components/theater/LayoutSnapshot.svelte',
		selector: '.preview',
		sizes: ['inline-size: 260px', 'block-size: 140px'],
		why: 'the wall in miniature: a tooltip is as wide as its content, so a share of it would be a loop'
	},
	{
		where: 'lib/components/theater/LayoutSnapshot.svelte',
		selector: '.preview',
		sizes: ['gap: 3px'],
		why: 'the line between the cells of the miniature; the space scale has 2 and 4 and no 3'
	},
	{
		where: 'lib/components/theater/LayoutSnapshot.svelte',
		selector: '.snapshot',
		sizes: ['gap: 3px'],
		why: 'the name over the miniature, as far off as its cells are from each other; the space scale has no 3'
	},
	{
		where: 'lib/components/theater/StallBar.svelte',
		selector: '.picker :global(.pick)',
		sizes: ['inline-size: 44px'],
		why: 'one width whether the picker is on or off; `--touch-target` is also 44 here and grows on a phone'
	},
	{
		where: 'lib/library/AddFolder.svelte',
		selector: ':global(.add-sheet)',
		sizes: ['block-size: min(80vh, 56rem)'],
		why: 'one height for every step of adding a folder, tall enough for the rule step whole'
	},
	{
		where: 'lib/library/FolderPicker.svelte',
		selector: '.viewport :global(.scroll-root)',
		sizes: ['max-block-size: 15rem'],
		why: "where the picker's list of folders starts to scroll"
	},
	{
		where: 'lib/settings-ui/ThemeChoices.svelte',
		selector: '.sample',
		sizes: ['block-size: 44px'],
		why: 'a theme in miniature: the height of the drawing'
	},
	{
		where: 'lib/settings-ui/ThemeChoices.svelte',
		selector: '.sample-accent',
		sizes: ['inline-size: 28px'],
		why: 'the mark in the accent inside that miniature'
	},
	{
		where: 'lib/settings-ui/TileMarksPicture.svelte',
		selector: '.picture',
		sizes: ['max-inline-size: 420px'],
		why: 'a tile drawn large enough to press its marks, not the size a grid draws one'
	},
	{
		where: 'lib/settings-ui/TileMarksPicture.svelte',
		selector: '.crossed::before, .crossed::after',
		sizes: ['block-size: 2px'],
		why: 'the thickness of the two strokes that cross a mark out'
	},
	{
		where: 'lib/settings-ui/UnlockSecrets.svelte',
		selector: '.locked :global(.input)',
		sizes: ['inline-size: min(320px, 100%)'],
		why: 'the widest the one password box grows'
	},
	{
		where: 'lib/settings-ui/Updates.svelte',
		selector: '.notes :global(.scroll-root)',
		sizes: ['max-block-size: 20rem'],
		why: 'where the notes of a release start to scroll'
	},
	{
		where: 'routes/downloads/+page.svelte',
		selector: '.narrowing :global(.find)',
		sizes: ['inline-size: min(220px, 100%)'],
		why: 'the widest the find box grows beside the filters'
	},
	{
		where: 'routes/theater/+page.svelte',
		selector: '.handle',
		sizes: ['inline-size: 102px'],
		why: "the drawn tab at the wall's foot that says the controls are there"
	}
];

const LENGTH =
	/(?:border-radius|box-shadow|gap|padding|margin|font-size)\s*:[^;]*?\b\d*\.?\d+(?:px|rem|em)\b/g;
const SIZE =
	/(?:block-size|inline-size|height|width|min-block-size|min-inline-size|max-block-size|max-inline-size|min-height|max-height|min-width|max-width)\s*:[^;]*?\b\d*\.?\d+(?:px|rem|em)\b/g;

/** @param {string} text */
const oneLine = (text) => text.trim().replace(/\s+/g, ' ');

/**
 * Every match of `shape` in a stylesheet, as the rule it stands in and the declaration it is in.
 *
 * @param {string} sheet
 * @param {RegExp} shape
 * @returns {Literal[]}
 */
function literalsIn(sheet, shape) {
	return [...sheet.matchAll(shape)].map(({ index }) => {
		const opens = sheet.lastIndexOf('{', index);
		const before = sheet.slice(0, Math.max(opens, 0));
		const starts = Math.max(...['{', '}', ';'].map((one) => before.lastIndexOf(one))) + 1;
		const from = Math.max(sheet.lastIndexOf(';', index), opens) + 1;
		const end = sheet.slice(index).search(/[;}]/);
		return {
			selector: oneLine(before.slice(starts)),
			declaration: oneLine(sheet.slice(from, end < 0 ? undefined : index + end))
		};
	});
}

/**
 * The literal lengths in a stylesheet (radius, shadow, gap, padding, margin, font-size).
 *
 * @param {string} sheet its comments blanked
 */
export const lengthsIn = (sheet) => literalsIn(sheet, LENGTH);

/**
 * The literal heights and widths in a stylesheet.
 *
 * A media or container query's condition (`@media (max-width: 767px)`) is a breakpoint, not a size
 * on a component: it is taken out first. So is the whole pixel a `round()` steps by, which is how a
 * size is rounded and not a size.
 *
 * @param {string} sheet its comments blanked
 */
export const sizesIn = (sheet) =>
	literalsIn(
		sheet
			.replace(/@(?:media|container)[^{]*\{/g, '')
			.replace(/\bround\(([^;{}]*?),\s*1px\s*\)/g, 'round($1)'),
		SIZE
	);

/** @param {string} where @param {string} selector @param {string} declaration */
const nameOf = (where, selector, declaration) => `${where} | ${selector} | ${declaration}`;

/**
 * What is left of `found` once the names in `drawn` are taken off, each at most once.
 *
 * @param {string} where the file, as the gates print it
 * @param {Literal[]} found
 * @param {Set<string>} met collects the names that were met, over every file of a run
 * @param {readonly Drawn[]} [drawn]
 * @returns {Literal[]}
 */
export function notNamed(where, found, met, drawn = DRAWN_TO_SIZE) {
	const names = new Set(
		drawn
			.filter((one) => one.where === where)
			.flatMap((one) => one.sizes.map((size) => nameOf(where, one.selector, size)))
	);
	return found.filter(({ selector, declaration }) => {
		const name = nameOf(where, selector, declaration);
		if (!names.has(name) || met.has(name)) return true;
		met.add(name);
		return false;
	});
}

/**
 * The names no declaration answered to: a thing since moved, resized or taken away.
 *
 * @param {Set<string>} met
 * @param {readonly Drawn[]} [drawn]
 * @returns {string[]}
 */
export const metNothing = (met, drawn = DRAWN_TO_SIZE) =>
	drawn
		.flatMap((one) => one.sizes.map((size) => nameOf(one.where, one.selector, size)))
		.filter((name) => !met.has(name));
