// SPDX-License-Identifier: AGPL-3.0-or-later
/* The GPU block on Performance: its words, and what somebody can type to find it. */
import { STILL_CHECKING } from './still-checking';
import type { Searchable } from './search';

export const COPY = {
	name: 'GPU',
	help: "Use your GPU for facial recognition, Smart Search and watermark recognition. It's faster than the CPU.",
	unsupported:
		"Sift can't find a supported GPU, so it uses the CPU. You need a dedicated NVIDIA or AMD GPU with a working driver.",
	alreadyCapable:
		'The computer running Sift already has GPU support that you installed yourself. Choose the GPU in Faces, Smart Search and Watermarks.',
	checking: STILL_CHECKING,
	ready:
		'Ready. Choose the GPU in Faces, Smart Search and Watermarks. Each one has its own setting.',
	missing: 'Your GPU driver is installed, but you still need to download GPU support.',
	/* Why the download, folded under the row that starts it. */
	why: "GPU support doesn't come with Sift, so facial recognition and Smart Search use the CPU until you download it. Updating Sift keeps it, and it doesn't replace anything on the computer running Sift.",
	downloading: 'Downloading GPU support',
	waiting: 'Queued',
	downloadingNow: 'Downloading',
	leave:
		'You can leave this page, and follow or cancel the download in Activity. If you cancel it, it continues from where it stopped the next time.',
	test: {
		label: 'Test the GPU',
		help: 'Run a model on your GPU to make sure it works.',
		testing: 'Testing',
		action: 'Run the test',
		passed: 'Passed',
		refused: 'Failed',
		said: 'Response from the GPU',
		noModel: "The GPU couldn't run a model.",
		failed: 'The test failed.',
		noAnswer:
			"The test didn't respond within two and a half minutes. If Sift is importing files, try again when it's done."
	},
	remove: {
		heading: 'GPU support',
		failed: "Sift couldn't delete GPU support. Try again.",
		/* What the group IS, said before the one act in it: the heading alone named a thing
		   nobody had been told about. */
		lede: 'GPU support lets facial recognition, Smart Search and watermark recognition use your GPU, which is faster. Without it, they use the CPU. Nothing else in Sift uses it.',
		label: 'Delete GPU support',
		help: 'Free up disk space. Facial recognition, Smart Search and watermark recognition use the CPU until you download GPU support again.',
		action: 'Delete',
		ask: 'Delete GPU support?',
		/* The size only where the server gave one: it is what having GPU support back costs. */
		consequence: (download: string | null) =>
			'Facial recognition, Smart Search and watermark recognition use the CPU until you download ' +
			`GPU support again.${download === null ? '' : ` The download is about ${download}.`}`,
		confirm: 'Delete GPU support'
	},
	install: {
		label: 'Download GPU support',
		help: 'Download the files Sift needs to use your GPU.',
		more: 'Sift downloads GPU support from its publisher and verifies it before installing it. It works with NVIDIA and AMD GPUs that have an up-to-date driver.',
		action: 'Download',
		note: (size: string, room: string) => `${size} to download. Needs ${room}`,
		room: (size: string) => `${size} of free space during installation`,
		defaultSize: 'about 1.3 GB',
		defaultRoom: 'about 3.1 GB of free space during installation',
		cannotStart:
			"Sift couldn't start the download. Check that the computer running Sift is connected to the internet."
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
