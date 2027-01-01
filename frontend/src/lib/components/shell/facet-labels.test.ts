import { afterEach, describe, expect, it } from 'vitest';

import { appearance } from '$lib/theme/appearance.svelte';
import { calendarDay } from '$lib/shell/when';

import {
	boxIcon,
	facetIcon,
	facetKeys,
	facetLabel,
	facetParams,
	facetRoute,
	facetsFor,
	facetValueIcon,
	bothNarrowings,
	fieldOf,
	facetValueLabel,
	filingField,
	filingLabel,
	picksAreRepeated,
	readFiling,
	rememberFacetNames,
	VALUE_GLYPH_FACETS
} from './facet-labels';

afterEach(() => {
	appearance.units = 'metric';
});

describe('a facet is called one thing, under either spelling', () => {
	it('reads the same whichever of its two names is used', () => {
		expect(facetLabel('hair')).toBe('Hair color');
		expect(facetLabel('hair_color')).toBe(facetLabel('hair'));
		expect(facetLabel('eyes')).toBe(facetLabel('eye_color'));
		expect(facetLabel('breasts')).toBe(facetLabel('breast_type'));
		expect(facetLabel('height')).toBe(facetLabel('height_cm'));
		expect(facetLabel('nationality')).toBe(facetLabel('country'));
	});

	it('wears the same glyph under either spelling', () => {
		expect(facetIcon('hair')).toBe(facetIcon('hair_color'));
		expect(facetIcon('nationality')).toBe(facetIcon('country'));
		expect(facetIcon('network')).toBe(facetIcon('parent'));
	});

	it("calls a person's country Nationality, which is whose it is rather than where a file is from", () => {
		expect(facetLabel('country')).toBe('Nationality');
		expect(facetLabel('parent')).toBe('Network');
	});

	it('hands back a key no noun declares, rather than inventing words for it', () => {
		expect(facetLabel('knitting')).toBe('knitting');
		expect(facetIcon('knitting')).toBeUndefined();
	});
});

describe('what a value reads as', () => {
	it('says an Added span as a person would, in the calendar words', () => {
		const first = calendarDay('2026-03-01');
		const last = calendarDay('2026-03-31');
		expect(first).not.toContain('2026-03');
		expect(facetValueLabel('added', '2026-03-01..2026-03-01')).toBe(first);
		expect(facetValueLabel('added', '2026-03-01..2026-03-31')).toBe(`${first} to ${last}`);
		expect(facetValueLabel('added', '2026-03-01..')).toBe(`from ${first}`);
		expect(facetValueLabel('added', '..2026-03-31')).toBe(`until ${last}`);
		expect(facetValueLabel('added', '7d')).toBe('7d');
		expect(facetValueLabel('added', '2026..2027')).toBe('2026..2027');
	});

	it('title-cases the enum word a stash-box sends', () => {
		expect(facetValueLabel('hair_color', 'BLONDE')).toBe('Blonde');
		expect(facetValueLabel('hair', 'BLONDE')).toBe('Blonde');
		expect(facetValueLabel('breast_type', 'BREAST_AUGMENTED')).toBe('Breast Augmented');
		expect(facetValueLabel('category', 'SCENE')).toBe('Scene');
	});

	it('leaves a name somebody CHOSE exactly as it is', () => {
		expect(facetValueLabel('tags', 'beach at sunset')).toBe('beach at sunset');
		expect(facetValueLabel('in', 'Sift Downloads')).toBe('Sift Downloads');
	});

	it('names a country from the one table that names them', () => {
		expect(facetValueLabel('country', 'US')).toBe('United States');
		expect(facetValueLabel('nationality', 'GB')).toBe('United Kingdom');
	});

	it('hands back a country code nothing claims, so a wrong one can be seen', () => {
		expect(facetValueLabel('country', 'ZZ')).toBe('ZZ');
	});

	it('puts the unit on a height band and leaves an age alone', () => {
		expect(facetValueLabel('height_cm', '160-169')).toBe('160-169 cm');
		expect(facetValueLabel('height', '200+')).toBe('200+ cm');
		expect(facetValueLabel('height', '<150')).toBe('<150 cm');
		expect(facetValueLabel('age', '27')).toBe('27');
		expect(facetValueLabel('age', '25-29')).toBe('25-29');
	});

	it('reads a height band in the system this account chose, under either spelling', () => {
		appearance.units = 'imperial';
		expect(facetValueLabel('height_cm', '160-169')).toBe('5 ft 3 in to 5 ft 6 in');
		expect(facetValueLabel('height', '200+')).toBe('6 ft 7 in and over');
		expect(facetValueLabel('height', '<150')).toBe('4 ft 11 in and under');
		appearance.units = 'metric';
		expect(facetValueLabel('height', '160-169')).toBe('160-169 cm');
	});

	it('says the whole fact on a presence row, in that facet s own words', () => {
		expect(facetValueLabel('linked', 'yes')).toBe('Enriched by a stash-box');
		expect(facetValueLabel('linked', 'no')).toBe('Not enriched');
		expect(facetValueLabel('disagrees', 'yes')).toBe('Has disagreements');
		expect(facetValueLabel('disagrees', 'no')).toBe('None');
		expect(facetValueLabel('cover', 'yes')).toBe('Has a cover photo');
		expect(facetValueLabel('cover', 'no')).toBe('No cover photo');
		expect(facetValueLabel('usernames', 'yes')).toBe('Has usernames');
		expect(facetValueLabel('mine', 'yes')).toBe('Yours');
		expect(facetValueLabel('mine', 'no')).toBe('Shared with you');
	});

	it('names the three kinds of file with the nouns the screen uses, on a row and on a chip', () => {
		expect(facetValueLabel('media', 'image')).toBe('Photos');
		expect(facetValueLabel('media', 'video')).toBe('Videos');
		expect(facetValueLabel('media', 'gif')).toBe('GIFs');
	});

	it('reads each of the seven duration bands as words while the value stays the filter', () => {
		expect(facetValueLabel('duration', '0s..<1m')).toBe('Under 1 minute');
		expect(facetValueLabel('duration', '1m..<3m')).toBe('1 to 3 minutes');
		expect(facetValueLabel('duration', '3m..<5m')).toBe('3 to 5 minutes');
		expect(facetValueLabel('duration', '5m..<15m')).toBe('5 to 15 minutes');
		expect(facetValueLabel('duration', '15m..<30m')).toBe('15 to 30 minutes');
		expect(facetValueLabel('duration', '30m..<60m')).toBe('30 to 60 minutes');
		expect(facetValueLabel('duration', '60m+')).toBe('60 minutes or more');
	});

	it('reads a band of an older cut as the stretch it holds, and an unknown one as stored', () => {
		expect(facetValueLabel('duration', '0s..<30s')).toBe('Under 30 seconds');
		expect(facetValueLabel('duration', '30s..<60s')).toBe('30 seconds to 1 minute');
		expect(facetValueLabel('duration', '60s..<3m')).toBe('1 to 3 minutes');
		expect(facetValueLabel('duration', '5m..<10m')).toBe('5 to 10 minutes');
		expect(facetValueLabel('duration', '10m..<20m')).toBe('10 to 20 minutes');
		expect(facetValueLabel('duration', '20m+')).toBe('Over 20 minutes');
		expect(facetValueLabel('size', '1gb+')).toBe('Over 1 GB');
		expect(facetValueLabel('duration', '0s..<60s')).toBe('0s..<60s');
		expect(facetValueLabel('duration', '5m..<20m')).toBe('5m..<20m');
	});

	it('names the files with no stars and the files shared with nobody', () => {
		expect(facetValueLabel('rating', 'none')).toBe('Not rated');
		expect(facetValueLabel('rating', '6')).not.toBe('Not rated');
		expect(facetValueLabel('sharing', 'none')).toBe('Not shared');
	});

	it('reads an O count as a number of times, and a kept range as its words', () => {
		expect(facetValueLabel('o_count', '0')).toBe('Never');
		expect(facetValueLabel('o_count', '1')).toBe('Once');
		expect(facetValueLabel('o_count', '7')).toBe('7 times');
		expect(facetValueLabel('o_count', '2..4')).toBe('2 to 4 times');
	});

	it('reads a file-size band as words while the value stays the filter', () => {
		expect(facetValueLabel('size', '0..<1mb')).toBe('Under 1 MB');
		expect(facetValueLabel('size', '1mb..<10mb')).toBe('1 to 10 MB');
		expect(facetValueLabel('size', '10mb..<100mb')).toBe('10 to 100 MB');
		expect(facetValueLabel('size', '100mb..<1gb')).toBe('100 MB to 1 GB');
		expect(facetValueLabel('size', '1gb..<5gb')).toBe('1 to 5 GB');
		expect(facetValueLabel('size', '5gb+')).toBe('5 GB or more');
	});

	it('hands back a size the column did not cut, rather than inventing words for it', () => {
		expect(facetValueLabel('size', '500mb+')).toBe('500mb+');
	});

	it('gives each stash-box Sift knows its own glyph, and nothing to one it does not', () => {
		expect(boxIcon('stashdb')).toBe('inventory_2');
		expect(boxIcon('pmvstash')).toBe('movie');
		expect(boxIcon('fansdb')).toBe('person_celebrate');
		for (const box of ['stashdb', 'pmvstash', 'fansdb']) {
			expect(facetValueIcon('enriched', box)).toBe(boxIcon(box));
			expect(facetValueIcon('created', box)).toBe(boxIcon(box));
		}
		expect(boxIcon('someone-elses-box')).toBeUndefined();
		expect(boxIcon(null)).toBeUndefined();
		expect(boxIcon(undefined)).toBeUndefined();
	});

	it('names every stash-box it has a word for, under both dimensions', () => {
		for (const box of ['stashdb', 'pmvstash', 'fansdb']) {
			expect(facetValueLabel('enriched', box)).toBe(
				`Stash-box: ${facetValueLabel('created', box)}`
			);
			expect(facetValueLabel('enriched', box)).not.toBe(box);
		}
		expect(facetValueLabel('enriched', 'stash')).toBe('A stash-box');
		expect(boxIcon('stash')).toBeUndefined();
	});

	it('names the two makers that are not a stash-box, under Created by', () => {
		expect(facetValueLabel('created', 'sift')).toBe('Sift');
		expect(facetValueLabel('created', 'me')).toBe('You');
		expect(facetValueIcon('created', 'sift')).toBeDefined();
		expect(facetValueIcon('created', 'sift')).not.toBe(facetValueIcon('created', 'stashdb'));
		expect(facetValueIcon('created', 'me')).not.toBe(facetValueIcon('created', 'sift'));
		expect(boxIcon('sift')).toBeUndefined();
		expect(boxIcon('me')).toBeUndefined();
	});

	it('draws a glyph per value only on the two columns whose rows are authors', () => {
		expect([...VALUE_GLYPH_FACETS].sort()).toEqual(['created', 'enriched']);
		for (const value of ['local', 'never', 'today', 'week', 'month', 'older']) {
			expect(facetValueIcon('enrichment', value), value).toBeUndefined();
			expect(facetValueLabel('enrichment', value), value).not.toBe(value);
		}
	});

	it('gives every way Sift itself enriches a file its own word and its own glyph', () => {
		const glyphs = new Set<string>();
		for (const [way, said] of [
			['faces', 'Sift, from a face'],
			['folder', 'Sift, from a folder name'],
			['filename', 'Sift, from a filename'],
			['watermark', 'Sift, from a watermark']
		]) {
			expect(facetValueLabel('enriched', way)).toBe(said);
			const glyph = facetValueIcon('enriched', way);
			expect(glyph).toBeDefined();
			glyphs.add(String(glyph));
		}
		expect(glyphs.size).toBe(4);
		expect(glyphs.has(String(facetValueIcon('enriched', 'stash')))).toBe(false);
	});

	it('keeps the name the server sent for an id, so a chip is not a ULID', () => {
		const id = '01ARZ3NDEKTSV4RRFFQ69G5FAV';
		expect(facetValueLabel('tags', id)).toBe(id);

		rememberFacetNames('tags', [{ value: id, count: 12, label: 'Beach' }]);

		expect(facetValueLabel('tags', id)).toBe('Beach');
	});
});

describe('the columns belong to the noun', () => {
	it('puts Sharing status beside the stars and the heart on files, as on every other wall', () => {
		for (const wall of ['asset', 'person', 'site', 'tag', 'collection', 'photo_set'] as const) {
			const keys = facetKeys(wall);
			expect(keys.slice(keys.indexOf('fav')).slice(0, 2), wall).toEqual(['fav', 'sharing']);
		}
	});

	it('gives each noun its own list, in the order that noun declares', () => {
		expect(facetKeys('person').slice(0, 5)).toEqual([
			'gender',
			'hair_color',
			'eye_color',
			'ethnicity',
			'country'
		]);
		expect(facetKeys('site')).toEqual([
			'parent',
			'tags',
			'enriched',
			'usernames',
			'cover',
			'created',
			'enrichment',
			'added',
			'rating',
			'fav',
			'sharing',
			'disagrees',
			'linked'
		]);
		expect(facetKeys('tag')).toEqual([
			'category',
			'parent',
			'enriched',
			'cover',
			'created',
			'enrichment',
			'added',
			'rating',
			'fav',
			'sharing',
			'disagrees',
			'linked'
		]);
		expect(facetKeys('collection')).toEqual([
			'mine',
			'tags',
			'cover',
			'created',
			'added',
			'rating',
			'fav',
			'sharing'
		]);
		expect(facetKeys('photo_set')).toEqual([
			'tags',
			'cover',
			'created',
			'added',
			'rating',
			'fav',
			'sharing'
		]);
		expect(facetKeys('person').slice(-9)).toEqual([
			'cover',
			'created',
			'enrichment',
			'added',
			'rating',
			'fav',
			'sharing',
			'disagrees',
			'linked'
		]);
		expect(facetKeys('download')).toEqual(['site']);
	});

	it('offers on a wall of files every facet a file has a value for', () => {
		const keys = facetKeys('asset');
		for (const key of ['created', 'fav', 'loops', 'photo_sets', 'left_out']) {
			expect(keys, key).toContain(key);
		}
		expect(facetLabel('created')).toBe('Created by');
		expect(facetLabel('parent', 'tag')).toBe('Part of');
		expect(facetLabel('parent', 'site')).toBe('Network');
	});

	it('reads who made a file in the words and the glyph of the Created by line', () => {
		expect(facetValueLabel('created', 'compress')).toBe('Sift, while compressing files');
		expect(facetValueLabel('created', 'edit')).toBe('Sift, while editing files');
		expect(facetValueLabel('created', 'download')).toBe('Sift, from a download');
		expect(facetValueLabel('created', 'swap')).toBe('Sift, from a Swap');
		expect(facetValueLabel('created', 'library')).toBe('Sift, from a library folder');
		expect(facetValueIcon('created', 'compress')).toBe('compress');
		expect(facetValueIcon('created', 'edit')).toBe('design_services');
		expect(facetValueIcon('created', 'swap')).toBe('swap_horiz');
		expect(facetValueLabel('created', 'me')).toBe('You');
		expect(facetValueLabel('fav', 'yes')).toBe('Favorite');
		expect(facetValueLabel('loops', 'none')).toBe('No Loops');
		expect(facetValueLabel('left_out', 'previews')).toBe('Hover previews');
	});

	it('opens a file wall on the five that were always first', () => {
		expect(facetKeys('asset').slice(0, 5)).toEqual(['media', 'tags', 'people', 'in', 'rating']);
	});

	it('offers file size as a column, in bands', () => {
		expect(facetKeys('asset')).toContain('size');
		expect(facetLabel('size')).toBe('File size');
	});

	it('declares a glyph for every facet of every noun', () => {
		for (const noun of [
			'asset',
			'person',
			'site',
			'tag',
			'collection',
			'photo_set',
			'download'
		] as const) {
			for (const facet of facetsFor(noun)) {
				expect(facet.icon, `${noun}.${facet.key} has no glyph`).toBeTruthy();
			}
		}
	});

	it('counts each noun through its own route', () => {
		expect(facetRoute('asset')).toBe('/assets/facets');
		expect(facetRoute('person')).toBe('/people/facets');
		expect(facetRoute('site')).toBe('/sites/facets');
		expect(facetRoute('tag')).toBe('/tags/facets');
		expect(facetRoute('collection')).toBe('/collections/facets');
		expect(facetRoute('photo_set')).toBe('/photo-sets/facets');
		expect(facetRoute('download')).toBe('/downloads/facets');
	});

	it('spells a multi-value pick the way the route it is talking to reads it', () => {
		expect(picksAreRepeated('asset')).toBe(false);
		expect(picksAreRepeated('person')).toBe(true);
		expect(picksAreRepeated('collection')).toBe(true);
	});
});

describe('what the bar has narrowed a wall to', () => {
	it('reads this noun s facets and nothing else out of the address', () => {
		const address = new URLSearchParams(
			'hair_color=BLONDE&hair_color=RED&country=US&sort=largest&from=01ABC&offset=60'
		);

		expect(facetParams('person', address)).toEqual({
			hair_color: ['BLONDE', 'RED'],
			country: ['US']
		});
	});

	it('leaves out a key that belongs to a DIFFERENT noun', () => {
		expect(facetParams('person', new URLSearchParams('category=SCENE'))).toEqual({});
	});

	it('drops an empty value, which narrows nothing and would draw an empty chip', () => {
		expect(facetParams('tag', new URLSearchParams('category=&enriched=fansdb'))).toEqual({
			enriched: ['fansdb']
		});
	});

	it('still reads a key that was a column and is not one any more', () => {
		expect(facetParams('person', new URLSearchParams('linked=yes'))).toEqual({
			linked: ['yes']
		});
		expect(facetParams('site', new URLSearchParams('linked=no'))).toEqual({
			linked: ['no']
		});
	});

	it('keeps the retired word out of the columns a panel offers', () => {
		for (const noun of ['person', 'site', 'tag'] as const) {
			expect(facetKeys(noun)).toContain('linked');
			expect(facetsFor(noun).map((one) => one.key)).not.toContain('linked');
		}
	});

	it('says a retired value in words, because a chip has only the address to go on', () => {
		expect(facetLabel('linked')).toBe('Stash-box link');
		expect(facetValueLabel('linked', 'yes')).toBe('Enriched by a stash-box');
		expect(facetValueLabel('linked', 'no')).toBe('Not enriched');
	});
});

describe('the field that names a kind of thing', () => {
	it("is the query language's own word for each kind with a page", () => {
		expect(fieldOf('person')).toBe('people');
		expect(fieldOf('tag')).toBe('tags');
		expect(fieldOf('site')).toBe('sites');
		expect(fieldOf('collection')).toBe('collections');
		expect(fieldOf('photo_set')).toBe('photo_sets');
		expect(fieldOf('song')).toBe('songs');
	});
});

describe('songs on the walls', () => {
	it('gives the Music wall its Artists column, the shared columns, and Sharing for an admin', () => {
		expect(facetsFor('song').map((one) => one.key)).toEqual([
			'artists',
			'cover',
			'created',
			'added',
			'rating',
			'fav',
			'sharing'
		]);
		expect(facetsFor('song').find((one) => one.key === 'sharing')?.admin).toBe(true);
		expect(facetLabel('artists', 'song')).toBe('Artists');
		expect(facetRoute('song')).toBe('/songs/facets');
	});

	it('draws the Artists column with its own glyph, not the People one', () => {
		const artists = facetsFor('song').find((one) => one.key === 'artists');
		expect(artists?.icon).toBe('artist');
	});

	it('offers Music on the files wall in place of the retired column, which a link still reads', () => {
		const columns = facetsFor('asset').map((one) => one.key);
		expect(columns).toContain('songs');
		expect(columns).not.toContain('music');
		expect(facetKeys('asset')).toContain('music');
		expect(facetLabel('songs', 'asset')).toBe('Music');
	});

	it('says AcoustID as a row of the Enriched by column, with the Music glyph', () => {
		expect(facetValueLabel('enriched', 'acoustid')).toBe('AcoustID, from the music');
		expect(facetValueIcon('enriched', 'acoustid')).toBe('music_note_2');
	});
});

describe('two narrowings on one wall', () => {
	it('asks for both where a file can carry several', () => {
		expect(bothNarrowings({ people: 'Jane Else' }, { people: 'Jane Doe' })).toEqual({
			people: ['Jane Doe', 'Jane Else']
		});
	});

	it('keeps an exclusion and a choice whole rather than gluing them together', () => {
		expect(bothNarrowings({ people: '-Jane Else' }, { people: 'Jane Doe' }).people).toEqual([
			'Jane Doe',
			'-Jane Else'
		]);
		expect(bothNarrowings({ tags: 'beach|sunset' }, { tags: 'blue' }).tags).toEqual([
			'blue',
			'beach|sunset'
		]);
	});

	it('does not ask twice for a value both sides carry', () => {
		expect(bothNarrowings({ tags: 'beach' }, { tags: 'beach' })).toEqual({ tags: 'beach' });
	});

	it('keeps every value of a name the address gave more than once', () => {
		expect(bothNarrowings({ tags: ['beach', 'sunset'] }, { tags: 'blue' }).tags).toEqual([
			'blue',
			'beach',
			'sunset'
		]);
	});

	it('lets the screen win a field a file has only one of', () => {
		expect(bothNarrowings({ fav: 'no' }, { fav: 'yes' })).toEqual({ fav: 'yes' });
		expect(bothNarrowings({ rating: '6' }, { rating: '8' })).toEqual({ rating: '8' });
	});

	it('leaves the address alone where the screen names nothing', () => {
		expect(bothNarrowings({ tags: 'beach', q: 'sunset' }, {})).toEqual({
			tags: 'beach',
			q: 'sunset'
		});
	});
});

describe('the files of one History line, as the chip says them', () => {
	it('reads the group back off the address, a box name holding the separator included', () => {
		expect(readFiling('filed', 's1~download~2026-09-12')).toEqual({
			parameter: 'filed',
			subject: 's1',
			source: 'download',
			day: '2026-09-12',
			box: null
		});
		expect(readFiling('named', 'p1~stash_box~2026-09-12~odd~name')?.box).toBe('odd~name');
		expect(readFiling('tagged', 't1~~')).toMatchObject({ source: null, day: null });
	});

	it('refuses what is not a group, so the chip shows the address as it stands', () => {
		expect(readFiling('filed', 'garbage')).toBeNull();
		expect(readFiling('filed', 's1~download')).toBeNull();
		expect(readFiling('filed', '~download~2026-09-12')).toBeNull();
		expect(readFiling('filed', 's1~download~yesterday')).toBeNull();
	});

	it('says the thing, who did it and the day', () => {
		const line = readFiling('filed', 's1~download~2026-09-12')!;

		expect(`${filingField('filed')}: ${filingLabel(line, 'Instagram')}`).toBe(
			'filed under: Instagram by Sift on Sep 12, 2026'
		);
	});

	it('says who in the words the History uses for each source', () => {
		const byHand = readFiling('tagged', 't1~~2026-09-12')!;
		const byBox = readFiling('named', 'p1~stash_box~2026-09-12~fansdb')!;
		const byNoOneBox = readFiling('named', 'p1~stash_box~2026-09-12')!;

		expect(filingLabel(byHand, 'poolside')).toBe('poolside by hand on Sep 12, 2026');
		expect(filingLabel(byBox, 'Neve Alder')).toBe('Neve Alder by fansdb on Sep 12, 2026');
		expect(filingLabel(byNoOneBox, 'Neve Alder')).toBe('Neve Alder by a stash-box on Sep 12, 2026');
	});

	it('names the year every time, and says so where the line has no day', () => {
		expect(filingLabel(readFiling('filed', 's1~sift~2023-11-14')!, 'Instagram')).toBe(
			'Instagram by Sift on Nov 14, 2023'
		);
		expect(filingLabel(readFiling('filed', 's1~~')!, 'Instagram')).toBe(
			'Instagram by hand, with no date recorded'
		);
	});

	it('reads the UTC day the line counted, not the local one', () => {
		expect(filingLabel(readFiling('filed', 's1~sift~2026-01-01')!, 'Instagram')).toBe(
			'Instagram by Sift on Jan 1, 2026'
		);
	});

	it('says what the thing is rather than an id, where the viewer may not be told its name', () => {
		const line = readFiling('filed', 's1~sift~2026-09-12')!;

		expect(filingLabel(line, null)).toBe('a Site by Sift on Sep 12, 2026');
		expect(filingLabel({ ...line, parameter: 'tagged' }, null)).toBe(
			'a Tag by Sift on Sep 12, 2026'
		);
		expect(filingLabel({ ...line, parameter: 'named' }, null)).toBe(
			'somebody by Sift on Sep 12, 2026'
		);
	});
});

describe('the Created by column on the walls of things', () => {
	it('names the task Sift made each by, as the thing page says it', () => {
		expect(facetValueLabel('created', 'facial_fingerprints')).toBe(
			'Sift, from facial fingerprints'
		);
		expect(facetValueLabel('created', 'folder')).toBe('Sift, from a folder name');
		expect(facetValueLabel('created', 'filename')).toBe('Sift, from a filename');
		expect(facetValueLabel('created', 'stash')).toBe('Sift, from a stash-box');
		expect(facetValueLabel('created', 'sift')).toBe('Sift');
	});
});
