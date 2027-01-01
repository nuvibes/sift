// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';
import { sayDuration } from '$lib/shell/duration';
import { sayWindow } from '$lib/shell/when';
import { ESTIMATING } from '$lib/jobs/estimating';
import { counted, filesSaid } from '$lib/entity/entity-counts';

export const MEASURE_ANCHOR = 'performance.measure';
export const KEEPING_UP_ANCHOR = 'performance.keeping_up';
export const MEASURE_ROW = 'performance.benchmark';
export const CONCURRENCY_ANCHOR = 'performance.concurrency';
export const SHARES_ANCHOR = 'performance.drives';
export const RUN_SECONDS = 600;

const capitalized = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);

const STAGES: Record<string, string> = {
	decoder: 'Testing how fast the computer running Sift decodes video\u2026',
	storage: 'Testing the speed of your drives and network shares\u2026',
	previews: 'Testing previews on your GPU\u2026',
	tuning: 'Finding the fastest way to run each model\u2026',
	models: 'Testing the speed of each model\u2026',
	together: 'Testing everything at the same time\u2026'
};

export const COPY = {
	lede: 'See the hardware of the computer running Sift, and choose how many tasks run at the same time.',
	suggesting: 'Suggest downloading the models',
	hardware: {
		thisDevice: 'This device',
		sifts: 'The computer running Sift',
		copy: 'Copy',
		copied: 'Copied',
		copyDetails: 'Copy these details',
		cpu: 'CPU',
		threads: 'Threads',
		memory: 'Memory',
		gpu: 'GPU',
		alsoInstalled: 'Also installed',
		unnamedGpu: "A GPU that doesn't report its model",
		usesThisOne: ' (Sift uses this one)',
		unnamedPresent: "Found, but the GPU doesn't report its model",
		noGpu: 'None Sift can use',
		driver: 'Driver',
		encoders: 'Video encoders',
		noEncoders: 'None. The CPU transcodes video',
		unknown: 'Unknown',
		elsewhere:
			"You're using a library on the computer running Sift, which does all of the work. This device only plays video.",
		faces: 'Recognizing faces',
		smartSearch: 'Smart Search',
		converting: 'Converting video'
	},
	measure: {
		name: 'Benchmarking the computer running Sift',
		row: 'Benchmark the computer running Sift',
		help: 'Test how fast the computer running Sift is. Settings on Automatic use the results.',
		lede: 'The benchmark finds how many tasks Sift can run at the same time without slowing down. It tests video encoding and decoding, previews on your GPU, each installed model, and the speed of every drive and network share in your library. Each test has a time limit.',
		about: (seconds = 0, timed = false): string =>
			seconds ? `${COPY.measure.lede} ${COPY.measure.takes(seconds, timed)}` : COPY.measure.lede,
		takes: (seconds: number, timed: boolean) =>
			timed
				? `The last benchmark took ${sayDuration(seconds) ?? 'a moment'}. It never takes more than 10 minutes, and uses most of the computer running Sift.`
				: 'The benchmark takes up to 10 minutes, and uses most of the computer running Sift.',
		left: (seconds?: number | null, most = false): string => {
			if (seconds === null || seconds === undefined) return `Time left: ${ESTIMATING}`;
			if (seconds < 60) return `${capitalized(sayWindow(seconds, seconds))} left.`;
			const minutes = Math.ceil(seconds / 60);
			const said = `${counted(minutes)} ${minutes === 1 ? 'minute' : 'minutes'} left.`;
			return most ? `Up to ${said}` : said;
		},
		quiet:
			'Close demanding apps such as games and video editors first, so the results are accurate.',
		cancel: 'Cancel',
		canceled: (measured: boolean) =>
			measured
				? 'Benchmark canceled. If you run it again within two days, it continues from where it stopped.'
				: 'Benchmark canceled.',
		cannotCancel: "Sift couldn't cancel the benchmark.",
		skip: 'Skip',
		skipHelp:
			'Import your folder now with the default settings. You can run the benchmark later in Settings > Performance.',
		busy: 'Benchmarking\u2026 The computer running Sift is busy until this is done.',
		round: (at: number, of: number) =>
			`Round ${at} of up to ${of}. Each round encodes more clips at the same time than the last one. This ends early if the computer running Sift can't keep up.`,
		roundsDone: (done: number, of: number, more: boolean) =>
			`Finished ${done} of up to ${of} encoding rounds.${more ? ' One more round tests a number between the two fastest.' : ''}`,
		stage: (step: string): string | undefined => STAGES[step],
		run: 'Run the benchmark',
		again: 'Run the benchmark again',
		unmeasured:
			'The benchmark runs when you add your first folder. Until then, Generate and Identify use a slower way to read files from network shares.',
		unsure: (n: number) =>
			`${n === 1 ? "This result wasn't" : "These results weren't"} clear, so Automatic keeps the previous ${n === 1 ? 'one' : 'ones'}.`,
		wholeToCome: (byItself: boolean) =>
			`Sift ran a short benchmark so it could start importing your first folder. ${byItself ? "The full benchmark runs automatically when Sift doesn't have other tasks and nobody is using the computer running Sift. To run it now, click Run the benchmark again." : "The full benchmark hasn't run yet. Click Run the benchmark again to start it."}`,
		open: 'Open',
		review: 'Review',
		failed: (why: string) =>
			`The benchmark didn't finish: ${why}. Sift keeps your current numbers.`,
		automatic: 'automatic',
		applying: 'Saving\u2026',
		apply: (n: number) => (n === 1 ? 'Use the measured number' : `Use the ${n} measured numbers`),
		yours: (n: number) =>
			n === 1
				? "You set this number yourself, so Sift doesn't change it. Choose Automatic to use the benchmark's result."
				: "You set these numbers yourself, so Sift doesn't change them. Choose Automatic to use the benchmark's results.",
		agrees: "Sift already uses the benchmark's results.",
		matched: (n: number) =>
			n === 1
				? "Sift already uses the benchmark's other result."
				: `Sift already uses the benchmark's other ${counted(n)} results.`,
		disturbed: (warnings: string[]) =>
			warnings.length === 1
				? `${warnings[0]} That result may be inaccurate.`
				: `${counted(warnings.length)} results may be inaccurate because other apps were busy. Open What the benchmark measured to see which ones.`,
		matches: 'Numbers Sift uses',
		notEnough: "The benchmark didn't get enough results. Run it again.",
		stands: (day: string) =>
			`The last benchmark's results weren't accurate enough, so Sift kept the ones from ${day}. Close your other apps and run it again.`,
		decode: (fps: number, ms: number, share: boolean) =>
			`Decodes about ${counted(fps)} frames a second at 720p, and one seek into a file costs about ${ms} ms.${share ? " On a network share, Generate and Identify weigh both figures against the share's speed to choose how to read each file." : ''}`,
		measuredHere: 'Measured on the computer running Sift.',
		found: 'What the benchmark measured',
		shares: 'Your drives and shares',
		sharesKeywords: 'drive drives disk nas network share shares speed read mb/s folders',
		seekSpeeds:
			'These speeds are for skipping around inside files, like when you play a video. Copying files is much faster.',
		shareReads: (n: number) =>
			`${n === 1 ? 'Sift uses 1 read at a time on every network share' : `Sift uses ${counted(n)} simultaneous reads on every network share`}. In each share's Details, the line in bold is where the share stopped getting faster. On a share, reading is the slow part. Sift imports files at the pace the share can serve, however busy the rest of the computer running Sift is.`,
		notMeasured: (why: string) => `Not measured: ${why}.`,
		unmeasuredShort: 'Not measured',
		folderCount: (n: number) => `${counted(n)} library ${n === 1 ? 'folder' : 'folders'}`,
		rate: (mbps: number) => `${counted(mbps >= 100 ? Math.round(mbps) : mbps)} MB/s`,
		upTo: (mbps: number) => `Up to ${COPY.measure.rate(mbps)}`,
		readsAt: (n: number) =>
			n === 1 ? 'Reads 1 file at a time' : `Sift uses ${n} simultaneous reads`,
		quickestAt: (n: number) =>
			n === 1 ? 'Quickest reading 1 file at a time' : `Quickest at ${n} simultaneous reads`,
		widerReads:
			"Sift uses more simultaneous reads than the bold line shows. Most of them are small, so this doesn't slow it down.",
		reads: (n: number) => (n === 1 ? '1 read' : `${n} simultaneous reads`),
		details: 'Details',
		level: (n: number) => `${n} at the same time`,
		photos: 'Photos opened per second',
		photosRate: (each: number, mbps: number) => `${counted(each)} (${COPY.measure.rate(mbps)})`,
		listed: 'Files and folders listed per second',
		achieved: "Sift's own reads, last ten minutes",
		achievedRate: (mbps: number, percent: number | null | undefined) =>
			`${COPY.measure.rate(mbps)}${percent === null || percent === undefined ? '' : `, ${percent}% of the top speed`}`,
		readSince: 'Read since Sift started',
		notReadYet: 'Nothing yet',
		perShare: 'Files read per share',
		folders: 'Library folders',
		gpu: 'Previews on your GPU',
		previews: (each: number) => `${each.toFixed(2)} previews a second`,
		models: 'Installed models',
		modelOn: (name: string, device: string) => `${name} on the ${device === 'cpu' ? 'CPU' : 'GPU'}`,
		files: (each: number) => `${each.toFixed(2)} files a second`,
		levelFailed: (failed: number, atOnce: number, each: number) =>
			`${each > 0 ? `${COPY.measure.files(each)}, then` : `${COPY.measure.unmeasuredShort}:`} ${failed < atOnce ? `${counted(failed)} of ${filesSaid(atOnce)}` : filesSaid(failed)} failed`,
		perFile: (seconds: number, memory?: number | null, gpu?: number | null) =>
			`One task takes about ${seconds.toFixed(1)} seconds for each file.${memory ? ` One task takes up to ${counted(memory)} MB of memory.` : ` The memory one task takes wasn't measured.`}${gpu ? ` Loading the model took ${counted(gpu)} MB on the GPU.` : ''}`,
		cannotStart: "Sift couldn't start the benchmark.",
		stopped: 'The benchmark stopped responding.',
		cannotSave: "Sift couldn't save those numbers."
	},
	pause: {
		tiny: 'under a tenth of a second',
		seconds: (s: string) => `${s} seconds`
	},
	keepingUp: {
		name: 'Is Sift keeping up?',
		searchHelp: 'See whether Sift has frozen or slowed down since it started.',
		yes: "Yes. Sift hasn't frozen or slowed down since it started.",
		times: (n: number) => `${n.toLocaleString()} ${n === 1 ? 'time' : 'times'}`,
		measuring: (times: string) =>
			`Sift slowed down ${times} during the benchmark on purpose, so this doesn't include it.`,
		was: {
			loop: (times: string, pause: string) =>
				`Not always. Sift has frozen ${times} since it started, for up to ${pause}.`,
			threads: (times: string, pause: string) =>
				`Not always. Video and file tasks have had to wait ${times} since Sift started, for up to ${pause}.`,
			database: (times: string, pause: string) =>
				`Not always. Pages have had to wait for the database ${times} since Sift started, for up to ${pause}.`,
			queue: (times: string, pause: string) =>
				`Not always. Sift has fallen behind ${times} since it started, by up to ${pause}.`
		},
		now: {
			threads: (pause: string) =>
				`Not right now. Video and file tasks have been waiting for ${pause}, so videos may stutter.`,
			database: (pause: string) =>
				`Not right now. Pages have been waiting ${pause} for the database, so they load slowly.`,
			queue: (pause: string) => `Not right now. Sift is ${pause} behind, so pages load slowly.`
		},
		busyHelp:
			'Sift is running a demanding task, such as a scan or facial recognition. To free up the computer running Sift, lower the numbers in Concurrency.',
		details: 'See the details',
		what: 'What',
		longest: 'Longest',
		timesHeading: 'Times',
		rightNow: 'Right now',
		clear: 'clear',
		loop: 'Sift itself',
		threads: 'Video and file work',
		database: 'Screens reading the database',
		queue: 'Work waiting for Sift',
		explain:
			'Sift itself: how long all of Sift was frozen. Video and file work: how long tasks waited to start. Screens reading the database: how long pages waited for the database. Work waiting for Sift: how long it took Sift to catch up. Times is the number of waits of a quarter of a second or more since Sift started.',
		sweeping: (what: string) =>
			`Sift is reading your whole library: ${what}. This has its own database connection and doesn't slow down your pages.`,
		slowLookups: (microseconds: string) =>
			`One database lookup took ${microseconds} microseconds when Sift started, which usually means the database is on a network drive. Move Sift's data to a local disk to make Sift faster.`,
		connections: (n: number) =>
			`Pages share ${n} database ${n === 1 ? 'connection' : 'connections'}, which you set in Concurrency > Tasks at the same time.`,
		unprotected: {
			lead: (times: string) =>
				`Since Sift started, some of the tools it runs had Sift's full permissions instead of limited ones: ${times}.`,
			share: 'A file on a network share, which is expected when the library lives on one',
			refused: 'Windows refused the limited permissions',
			program: (name: string) => `${name} can't start with limited permissions`,
			reason: (why: string, times: string) => `${why}: ${times}`
		}
	},
	much: {
		name: 'Concurrency',
		help: 'Choose how many tasks run at the same time. More tasks finish sooner, but can slow down the computer running Sift.',
		edit: 'Edit',
		editLabel: 'Edit concurrency',
		atOnce: 'Background work',
		faces: 'Recognizing faces',
		facesHelp:
			'Choose how much of the computer running Sift facial recognition can use. Smart Search uses the number of tasks above.',
		ceilings: "Automatic uses the benchmark's results. Manual uses the numbers you choose.",
		automatic: 'Automatic',
		automaticNote: 'Uses the share the benchmark measured',
		recognitionWhy: 'Choose Share to set this number yourself.'
	},
	report: {
		name: 'For a bug report',
		lede: 'See what Sift has been doing since it started, and copy the details into a bug report.',
		copy: 'Copy',
		copied: 'Copied',
		copyLabel: 'Copy the figures for a bug report',
		work: 'Work',
		times: 'Times',
		total: 'Total',
		slowest: 'Slowest',
		read: 'Read',
		most: 'Most rows in one read'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.measure.name,
		section: 'performance',
		key: MEASURE_ANCHOR,
		help: COPY.measure.help,
		keywords:
			'self-test self test benchmark measure measuring tune speed cpu encode decode network share'
	},
	{
		name: COPY.keepingUp.name,
		section: 'performance',
		key: KEEPING_UP_ANCHOR,
		help: COPY.keepingUp.searchHelp,
		keywords: 'slow stutter freeze pause health responsive lag queue database workers keeping up'
	},
	{
		name: COPY.hardware.thisDevice,
		section: 'performance',
		keywords: 'this device hardware cpu memory ram computer'
	},
	{
		name: COPY.measure.row,
		key: MEASURE_ROW,
		section: 'performance',
		keywords: 'benchmark measure speed test this device disk'
	},
	{
		name: COPY.measure.shares,
		key: SHARES_ANCHOR,
		section: 'performance',
		keywords: COPY.measure.sharesKeywords
	},
	{
		name: COPY.measure.gpu,
		section: 'performance',
		keywords: 'gpu graphics card nvenc encoder previews benchmark'
	},
	{
		name: COPY.measure.matches,
		section: 'performance',
		keywords: 'benchmark numbers measured already used automatic settings'
	},
	{
		name: COPY.suggesting,
		key: 'performance.suggesting',
		section: 'performance',
		keywords: 'suggest download models browse new install not now'
	},
	{
		name: COPY.measure.models,
		section: 'performance',
		keywords: 'models faces smart search watermarks recognition benchmark memory'
	},
	{
		name: COPY.much.name,
		key: CONCURRENCY_ANCHOR,
		section: 'performance',
		help: COPY.much.help,
		keywords:
			'concurrency how much at the same time tasks workers previews scans network share reads faces budget share threads gentler faster automatic manual ceiling limit'
	},
	{
		name: COPY.much.atOnce,
		section: 'performance',
		keywords: 'background work at the same time workers threads cpu'
	},
	{
		name: COPY.much.faces,
		section: 'performance',
		keywords: 'recognizing faces at the same time workers speed'
	}
];
