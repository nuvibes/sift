// SPDX-License-Identifier: AGPL-3.0-or-later
/* The GPU block on Performance: its words, and what somebody can type to find it. */
import { STILL_CHECKING } from './still-checking';
import type { Searchable } from './search';

export const COPY = {
	name: 'GPU',
	help: 'Run face recognition, Smart Search and watermark reading on your GPU, faster than on the CPU.',
	unsupported:
		"Sift can't see a GPU it can use on the computer running Sift, so Smart Search and face recognition run on the CPU. Sift needs an NVIDIA or AMD GPU that isn't built into the CPU, with a working driver.",
	alreadyCapable:
		"The computer running Sift already has its own GPU support, which Sift doesn't replace, so there's nothing to download. Choose the GPU under Faces, Smart Search and Watermarks.",
	checking: STILL_CHECKING,
	ready:
		'Ready. Choose the GPU under Faces, Smart Search and Watermarks, which each decide separately what to run on.',
	missing:
		"Your GPU driver is already installed. What's missing is GPU support, which Sift can download.",
	/* Why the download, folded under the row that starts it. */
	why: "Sift comes without GPU support, so Smart Search and face recognition run on the CPU until you download it. Sift downloads GPU support once and keeps it beside its database. Installing an update doesn't delete GPU support, and nothing already on the computer running Sift is replaced.",
	downloading: 'Downloading GPU support',
	waiting: 'Queued',
	downloadingNow: 'Downloading',
	leave:
		'You can leave this screen while the download continues, and follow or cancel it in Activity. A canceled download keeps what it already has, so starting again downloads only the rest.',
	test: {
		label: 'Test the GPU',
		help: 'Check that the GPU works by running a model on it, because an installed GPU can still fail.',
		testing: 'Testing',
		action: 'Run the test',
		passed: 'Passed',
		refused: 'Failed',
		said: 'What the GPU reported',
		noModel: "The GPU didn't run a model.",
		failed: 'The test failed.',
		noAnswer:
			"The test didn't answer in two and a half minutes. If an import is running, try again when it's done."
	},
	remove: {
		heading: 'GPU support',
		failed: "GPU support couldn't be deleted. Try again.",
		/* What the group IS, said before the one act in it: the heading alone named a thing
		   nobody had been told about. */
		lede: 'GPU support is the download that lets face recognition, Smart Search and watermark reading run on your GPU, which is faster. Without GPU support, all three run on the CPU, which works the same but more slowly. Nothing else in Sift uses GPU support.',
		label: 'Delete GPU support',
		help: 'Free the space GPU support takes, and run recognition on the CPU until you download GPU support again.',
		action: 'Delete',
		ask: 'Delete GPU support?',
		/* The size only where the server gave one: it is what having GPU support back costs. */
		consequence: (download: string | null) =>
			'Smart Search, face recognition and watermark reading run on the CPU until you download ' +
			`GPU support again.${download === null ? '' : ` The download is about ${download}.`}`,
		confirm: 'Delete GPU support'
	},
	install: {
		label: 'Download GPU support',
		help: 'Download what Sift needs to run face recognition, Smart Search and watermark reading faster, on your GPU.',
		more: 'Sift downloads GPU support once from its publisher, checks the download against a published fingerprint before unpacking it, and keeps it in its own folder. GPU support works with any NVIDIA or AMD GPU a current driver supports.',
		action: 'Download',
		note: (size: string, room: string) => `${size} to download, needing ${room}`,
		room: (size: string) => `${size} free while it installs`,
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
		keywords:
			'gpu graphics card nvidia amd radeon cuda hardware acceleration faster recognition test card'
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
