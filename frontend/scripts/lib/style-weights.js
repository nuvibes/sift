import { readFileSync } from 'node:fs';
import { basename, join, relative } from 'node:path';

import { selectorSpecificity } from '@csstools/selector-specificity';
import postcss from 'postcss';
import parser from 'postcss-selector-parser';
import { compile } from 'svelte/compiler';

import { everySvelteFile } from './tree.js';

const INSIDE = {
	background: ['background-color', 'background-image'],
	border: [
		'border-color',
		'border-style',
		'border-width',
		'border-block-end',
		'border-block-start',
		'border-inline-end',
		'border-inline-start'
	],
	'border-radius': [
		'border-end-end-radius',
		'border-end-start-radius',
		'border-start-end-radius',
		'border-start-start-radius'
	],
	'block-size': ['height'],
	flex: ['flex-basis', 'flex-grow', 'flex-shrink'],
	font: ['font-family', 'font-size', 'font-variant-numeric', 'font-weight', 'line-height'],
	gap: ['column-gap', 'row-gap'],
	'inline-size': ['width'],
	inset: ['inset-block', 'inset-inline'],
	'inset-block': ['inset-block-end', 'inset-block-start'],
	'inset-inline': ['inset-inline-end', 'inset-inline-start'],
	margin: ['margin-block', 'margin-inline'],
	'margin-block': ['margin-block-end', 'margin-block-start'],
	'margin-inline': ['margin-inline-end', 'margin-inline-start'],
	overflow: ['overflow-x', 'overflow-y'],
	padding: ['padding-block', 'padding-inline'],
	'padding-block': ['padding-block-end', 'padding-block-start'],
	'padding-inline': ['padding-inline-end', 'padding-inline-start']
};

const everyPart = (property) => [property, ...(INSIDE[property] ?? []).flatMap(everyPart)];

const OWN = /\.svelte-[a-z0-9]+/;

function subjectOf(selector) {
	const from = selector.nodes.findLastIndex((node) => node.type === 'combinator');
	const last = selector.nodes.slice(from + 1);
	const classes = last.filter((node) => node.type === 'class').map((node) => node.value);
	return {
		classes: new Set(classes.filter((name) => !name.startsWith('svelte-'))),
		own: last.some((node) => OWN.test(String(node))),
		tag: last.find((node) => node.type === 'tag')?.value,
		drawn: last.filter((node) => node.value?.startsWith('::')).join('')
	};
}

function rulesOf(file, source) {
	const css = compile(source, { css: 'external', filename: file }).css?.code;
	const rules = [];
	if (!css) return rules;
	postcss.parse(css).walkRules((rule) => {
		if (rule.parent.type === 'atrule' && rule.parent.name.endsWith('keyframes')) return;
		const sets = rule.nodes.filter(
			(node) => node.type === 'decl' && !node.prop.startsWith('--') && !node.important
		);
		for (const selector of parser().astSync(rule.selector).nodes) {
			const { a, b, c } = selectorSpecificity(selector);
			rules.push({
				file,
				selector: String(selector)
					.trim()
					.replace(/:where\(\.svelte-[a-z0-9]+\)|\.svelte-[a-z0-9]+/g, '')
					.replace(/\s+/g, ' '),
				weight: a * 1e6 + b * 1e3 + c,
				sets,
				...subjectOf(selector)
			});
		}
	});
	return rules;
}

const nameOf = (file) => basename(file, '.svelte');

function whatEachHolds(sources) {
	const found = (from, to) => {
		const path = to.startsWith('$lib/') ? join('src/lib', to.slice(5)) : join(from, '..', to);
		return sources.has(path) ? path : null;
	};
	const draws = new Map();
	const drawnBy = new Map([...sources.keys()].map((file) => [file, []]));
	for (const [file, source] of sources) {
		const named = source.matchAll(/(?:from\s+|import\(\s*)['"]([^'"]+\.svelte)['"]/g);
		draws.set(file, [...new Set([...named].map(([, to]) => found(file, to)).filter(Boolean))]);
		for (const one of draws.get(file)) drawnBy.get(one).push(file);
	}
	const below = (file, seen = new Set()) => {
		for (const one of draws.get(file)) {
			if (seen.has(one)) continue;
			seen.add(one);
			below(one, seen);
		}
		return seen;
	};
	const kept = new Map();
	return (file) => {
		if (kept.has(file)) return kept.get(file);
		const held = below(file);
		if (sources.get(file).includes('{@render')) {
			const handed = new RegExp(`<${nameOf(file)}\\b[\\s\\S]*?</${nameOf(file)}>`, 'g');
			for (const giver of drawnBy.get(file)) {
				const given = (sources.get(giver).match(handed) ?? []).join('\n');
				for (const one of draws.get(giver)) {
					if (!new RegExp(`<${nameOf(one)}\\b`).test(given)) continue;
					held.add(one);
					for (const deeper of below(one)) held.add(deeper);
				}
			}
		}
		kept.set(file, held);
		return held;
	};
}

function sameElement(one, other) {
	if (one.drawn !== other.drawn) return false;
	if (one.tag && other.tag && one.tag !== other.tag) return false;
	const [[first], [second]] = [one.classes, other.classes];
	return other.classes.has(first) || one.classes.has(second);
}

function clash(one, other) {
	const properties = [];
	for (const mine of one.sets) {
		for (const theirs of other.sets) {
			if (mine.value === theirs.value) continue;
			const parts = everyPart(theirs.prop);
			if (everyPart(mine.prop).some((part) => parts.includes(part))) properties.push(mine.prop);
		}
	}
	return [...new Set(properties)];
}

/** @param {string} root */
export async function styleMeetings(root) {
	const files = (await everySvelteFile(join(root, 'src'))).filter(
		(file) => !file.endsWith('.test.svelte')
	);
	const sources = new Map(files.map((file) => [relative(root, file), readFileSync(file, 'utf8')]));
	const rules = [...sources].flatMap(([file, source]) => rulesOf(file, source));
	const holds = whatEachHolds(sources);
	const named = rules.filter((rule) => rule.classes.size > 0);
	const meetings = [];
	for (const outer of named.filter((rule) => !rule.own)) {
		for (const inner of named) {
			if (outer.file === inner.file || (!inner.own && outer.file > inner.file)) continue;
			if (!sameElement(outer, inner)) continue;
			const meets =
				holds(outer.file).has(inner.file) || (!inner.own && holds(inner.file).has(outer.file));
			const properties = meets ? clash(outer, inner) : [];
			if (properties.length > 0) meetings.push({ outer, inner, properties });
		}
	}
	return { rules: rules.length, meetings };
}
