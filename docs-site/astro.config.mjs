// SPDX-License-Identifier: AGPL-3.0-or-later
import { copyFileSync, existsSync, readFileSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { satteri } from '@astrojs/markdown-satteri';

const menu = JSON.parse(
	readFileSync(new URL('./generated/sidebar.json', import.meta.url), 'utf-8')
);

const site = process.env.SIFT_DOCS_SITE ?? 'https://nuvibes.github.io';
const base = process.env.SIFT_DOCS_BASE ?? '/sift';

const PREVIEW = new URL(`${base.replace(/\/$/, '')}/og-image.png`, site).href;

const DISCORD = 'https://discord.gg/VjHQDA3kSw';

function lockup() {
	const source = readFileSync(
		new URL('../frontend/src/lib/brand/Wordmark.svelte', import.meta.url),
		'utf-8'
	);
	const svg = source.match(/<svg\b[\s\S]*<\/svg>/)?.[0];
	if (!svg || !svg.includes('style:height=')) {
		throw new Error('frontend/src/lib/brand/Wordmark.svelte no longer holds the lockup <svg>');
	}
	return svg.replace(/\s*style:height="[^"]*"/, ' aria-hidden="true"');
}

const FONT_PACKAGES = { archivo: '@fontsource-variable/archivo' };
const require = createRequire(import.meta.url);

const fontLicences = {
	name: 'sift-font-licences',
	hooks: {
		'astro:build:done': ({ dir }) => {
			const out = join(fileURLToPath(dir), '_astro');
			const families = new Set(
				readdirSync(out)
					.filter((name) => name.endsWith('.woff2'))
					.map((name) => name.split('-')[0])
			);
			for (const family of families) {
				const pkg = FONT_PACKAGES[family];
				if (!pkg) throw new Error(`${family}: a font with no package to take its licence from`);
				const licence = join(dirname(require.resolve(`${pkg}/package.json`)), 'LICENSE');
				if (!readFileSync(licence, 'utf-8').includes('SIL Open Font License')) {
					throw new Error(`${pkg}: its LICENSE does not read as the SIL Open Font License`);
				}
				copyFileSync(licence, join(out, `${family}-LICENSE.txt`));
			}
			copyFileSync(
				new URL('../frontend/static/brand/favicon.svg', import.meta.url),
				join(fileURLToPath(dir), 'favicon.svg')
			);
		}
	}
};

function inSite(url) {
	if (!url.startsWith('/') || url.startsWith('//')) return url;
	const [path, hash] = url.split('#');
	const first = '/' + (path.split('/')[1] ?? '');
	const page = menu.routes[first] ?? path;
	const slash = page.endsWith('/') ? page : `${page}/`;
	return `${base}${slash}${hash ? '#' + hash : ''}`;
}

const siftLinks = {
	name: 'sift-links',
	link(node, ctx) {
		const url = node.url === '{{discord}}' ? DISCORD : inSite(node.url);
		ctx.replaceNode(node, { ...node, url });
	}
};

const anchorLinks = {
	name: 'sift-anchor-links',
	hooks: {
		'astro:build:done': ({ dir }) => {
			const page = readFileSync(new URL('library/browse/index.html', dir), 'utf-8');
			if (!page.includes('class="sl-anchor-link"')) {
				throw new Error('Starlight no longer draws a heading link as .sl-anchor-link');
			}
		}
	}
};

const linkPreview = {
	name: 'sift-link-preview',
	hooks: {
		'astro:build:done': ({ dir }) => {
			const page = readFileSync(new URL('index.html', dir), 'utf-8');
			if (!page.includes(`property="og:image" content="${PREVIEW}"`)) {
				throw new Error('the pages no longer name their link preview picture');
			}
			if (!existsSync(new URL('og-image.png', dir))) {
				throw new Error('og-image.png, the link preview picture, was not built');
			}
		}
	}
};

const pages = (items) => items.map((slug) => ({ slug }));

export default defineConfig({
	site,
	base,
	markdown: { processor: satteri({ mdastPlugins: [siftLinks] }) },
	vite: { define: { __SIFT_LOCKUP__: JSON.stringify(lockup()) } },
	integrations: [
		starlight({
			title: 'Sift',
			description:
				'Sift is a feature-rich, intelligent media manager that lets you browse, download, watch, and organize your content.',
			head: [
				{ tag: 'meta', attrs: { property: 'og:image', content: PREVIEW } },
				{
					tag: 'meta',
					attrs: { property: 'og:image:alt', content: 'Sift. Browse. Download. Watch. Organize.' }
				}
			],
			customCss: ['@fontsource-variable/archivo/wght.css', './src/styles/sift.css'],
			components: {
				Hero: './src/components/Hero.astro',
				MarkdownContent: './src/components/MarkdownContent.astro',
				SiteTitle: './src/components/SiteTitle.astro',
				ThemeProvider: './src/components/ThemeProvider.astro',
				ThemeSelect: './src/components/ThemeSelect.astro'
			},
			social: [
				{ icon: 'github', label: 'GitHub', href: 'https://github.com/nuvibes/sift' },
				{ icon: 'discord', label: 'Discord', href: DISCORD }
			],
			editLink: { baseUrl: 'https://github.com/nuvibes/sift/edit/main/docs-site/' },
			lastUpdated: false,
			sidebar: [
				{ label: 'Get started', items: [{ autogenerate: { directory: 'get-started' } }] },
				{ label: 'Your library', items: pages(menu.library) },
				{
					label: 'Settings',
					items: menu.settings.map((group) => ({ label: group.label, items: pages(group.items) }))
				},
				{ slug: 'whats-new' },
				{ slug: 'help' },
				{ label: 'For developers', items: pages(['developers', 'developers/api']) }
			]
		}),
		fontLicences,
		anchorLinks,
		linkPreview
	]
});
