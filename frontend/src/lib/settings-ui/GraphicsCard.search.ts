// SPDX-License-Identifier: AGPL-3.0-or-later
/* The GPU block on Performance: its words, and what somebody can type to find it. */
import type { Searchable } from './search';

export const COPY = {
	name: 'GPU',
	help: 'Run face recognition, Smart Search and watermark reading on an NVIDIA GPU, faster than on the CPU.',
	unsupported:
		"Sift can't see a GPU it can use on the computer running Sift, so Smart Search and face recognition run on the CPU. Sift needs an NVIDIA GPU with a working driver.",
	alreadyCapable:
		"The computer running Sift already has a runtime that can use the GPU, so there's nothing to download and Sift doesn't replace it. Choose the GPU under Faces, Smart Search and Watermarks.",
	ready:
		'Ready. Choose the GPU under Faces, Smart Search and Watermarks, which each decide separately what to run on.',
	missing: "Your GPU driver is already installed and isn't what is missing.",
	/* Why the download, folded under the row that starts it. */
	why: "Sift ships the CPU-only build of its model runtime, so Smart Search and face recognition run on the CPU until the GPU build is added. Sift downloads the GPU build once and keeps it beside its database. Installing an update doesn't delete it, and nothing already on the computer running Sift is replaced.",
	downloading: 'Downloading GPU support',
	waiting: 'Waiting',
	downloadingNow: 'Downloading',
	leave:
		'You can leave this screen while the download continues, and follow or cancel it in Activity. A canceled download keeps what it already has, so starting again downloads only the rest.',
	test: {
		label: 'Test the GPU',
		help: "Run a real model on the GPU in a separate process, since a GPU that's present doesn't always work.",
		testing: 'Testing',
		action: 'Run the test',
		passed: 'Passed',
		refused: 'Refused',
		said: 'What the GPU reported',
		noModel: "It didn't run a model.",
		failed: 'The test failed.',
		noAnswer:
			"The test didn't answer in two and a half minutes. If an import is running, try again when it's done."
	},
	remove: {
		heading: 'GPU support',
		/* What the group IS, said before the one act in it: the heading alone named a thing
		   nobody had been told about. */
		lede: 'GPU support is the download that lets face recognition, Smart Search and watermark reading run on your NVIDIA GPU, which is faster. Without it they run on the CPU, where everything still works, only more slowly. Nothing else in Sift uses it.',
		label: 'Delete GPU support',
		help: 'Free its space and run face recognition, Smart Search and watermark reading on the CPU until you download it again.',
		action: 'Delete'
	},
	install: {
		label: 'Download the GPU runtime',
		help: 'Download the GPU build of the runtime Sift loads models with, and the NVIDIA libraries it needs.',
		more: 'Sift downloads it once from its publisher, checks it against a published fingerprint before unpacking it, and keeps it in its own folder. It works with any NVIDIA GPU a current driver supports.',
		action: 'Download',
		note: (size: string, room: string) => `${size} to download, needing ${room}`,
		room: (gb: string) => `${gb} GB free while it installs`,
		defaultSize: 'about 1.3 GB',
		defaultRoom: 'about 3.1 GB free while it installs',
		cannotStart:
			"Couldn't start the download. Check that the computer running Sift can reach the internet."
	},
	lastDownload: 'Last download'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.name,
		key: 'performance.graphics_card',
		section: 'performance',
		help: COPY.help,
		keywords: 'gpu graphics card nvidia cuda hardware acceleration faster recognition test card'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.test.label,
		section: 'performance',
		keywords: 'test gpu graphics card cuda check works'
	},
	{
		name: COPY.install.label,
		section: 'performance',
		keywords: 'download gpu runtime cuda graphics card install'
	},
	{
		name: COPY.remove.heading,
		key: 'performance.gpu-remove',
		section: 'performance',
		keywords: 'gpu support graphics card runtime'
	},
	{
		name: COPY.remove.label,
		section: 'performance',
		keywords: 'delete remove uninstall gpu runtime space'
	}
];
