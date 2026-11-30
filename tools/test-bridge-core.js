// Unit tests for the pure core of the CLI bridge in artlist-downloader.user.js.
// Run:  node tools/test-bridge-core.js
const fs = require('fs')
const path = require('path')
const vm = require('vm')
const assert = require('assert')

const src = fs.readFileSync(path.join(__dirname, '..', 'artlist-downloader.user.js'), 'utf8')
const m = src.match(/\/\/ <cli-bridge-core>([\s\S]*?)\/\/ <\/cli-bridge-core>/)
if (!m) throw new Error('cli-bridge-core markers not found in the userscript')

const ctx = { URL }
vm.createContext(ctx)
vm.runInContext(
    m[1] +
        `
this.api = { BRIDGE_KINDS, BRIDGE_ENDPOINTS, BRIDGE_QUERIES, BridgeInt, BridgeSearchVariables, BridgeExtract,
  BridgeGenres, BridgeItemId, BridgeEnrich, BridgeNormalizeItem, BridgeHostAllowed, BridgeCheckSetting, BridgeSafeJson }`,
    ctx
)
const A = ctx.api
// Objects built inside the vm carry that realm's prototypes; compare through JSON.
const plain = v => JSON.parse(JSON.stringify(v))

let passed = 0
function test(name, fn) {
    try { fn(); passed++; console.log('  ok   ' + name) }
    catch (e) { console.log('  FAIL ' + name + '\n       ' + e.message); process.exitCode = 1 }
}

// ---- search variables ---------------------------------------------------------------
test('music variables: defaults, and empty term becomes null', () => {
    const v = plain(A.BridgeSearchVariables('music', { query: '' }))
    assert.deepStrictEqual(v, {
        page: 1, take: 20, songSortType: 'STAFF_PICKS', vocalType: 'VOCAL_AND_INSTRUMENTS',
        categoryIds: [], excludedCategoryIds: [], searchTerm: null, isWithStemsOnly: false
    })
})

test('music variables: term, page, take and sort are used and clamped', () => {
    const v = plain(A.BridgeSearchVariables('music', { query: 'harp', page: '3', take: 5000, sort: 'newest' }))
    assert.strictEqual(v.searchTerm, 'harp')
    assert.strictEqual(v.page, 3)
    assert.strictEqual(v.take, 100)
    assert.strictEqual(v.songSortType, 'NEWEST')
    assert.strictEqual(plain(A.BridgeSearchVariables('music', { take: -4 })).take, 1)
    assert.strictEqual(plain(A.BridgeSearchVariables('music', { page: 'abc' })).page, 1)
})

test('sort values cannot smuggle anything but letters, digits and underscores', () => {
    const v = plain(A.BridgeSearchVariables('music', { sort: 'top"; drop--' }))
    assert.strictEqual(v.songSortType, 'TOPDROP')
})

test('sfx variables are strings the API expects', () => {
    assert.deepStrictEqual(plain(A.BridgeSearchVariables('sfx', { query: 'door', categories: [3, '4'] })),
        { categoryIds: '3,4', page: 1, sortBy: 'STAFF_PICKS', tags: '', term: 'door' })
})

test('footage variables: search terms is a list, sort is a number', () => {
    const v = plain(A.BridgeSearchVariables('footage', { query: 'drone', sort: '2' }))
    assert.deepStrictEqual(v.searchTerms, ['drone'])
    assert.strictEqual(v.sortType, 2)
    assert.strictEqual(v.includeAIContent, true)
    assert.deepStrictEqual(plain(A.BridgeSearchVariables('footage', { query: '' })).searchTerms, [])
})

test('categories keep numbers only, capped', () => {
    const v = plain(A.BridgeSearchVariables('music', { categories: ['5', 'x', 7, null, ...Array(40).fill(1)] }))
    assert.strictEqual(v.categoryIds.length, 20)
    assert.deepStrictEqual(v.categoryIds.slice(0, 2), [5, 7])
})

test('long queries are cut and unknown kinds throw', () => {
    assert.strictEqual(A.BridgeSearchVariables('sfx', { query: 'x'.repeat(999) }).term.length, 200)
    assert.throws(() => A.BridgeSearchVariables('video', {}), /unknown kind/)
})

test('every kind has an endpoint and a query naming its root field', () => {
    for (const k of A.BRIDGE_KINDS) {
        assert.ok(A.BRIDGE_ENDPOINTS[k].startsWith('https://search-api.artlist.io/'))
        assert.ok(A.BRIDGE_QUERIES[k].length > 100)
    }
    assert.ok(A.BRIDGE_ENDPOINTS.music.endsWith('/v2/graphql'))
    assert.ok(/songList\(/.test(A.BRIDGE_QUERIES.music))
    assert.ok(/sfxList\(/.test(A.BRIDGE_QUERIES.sfx))
    assert.ok(/clipList\(/.test(A.BRIDGE_QUERIES.footage))
})

// ---- extracting results -----------------------------------------------------------------
test('extract: music list and total', () => {
    const r = plain(A.BridgeExtract('music', { data: { songList: { songs: [{ songId: 1 }], totalResults: 3322 } } }))
    assert.deepStrictEqual(r, { raws: [{ songId: 1 }], total: 3322 })
})

test('extract: sfx and footage lists', () => {
    assert.strictEqual(A.BridgeExtract('sfx', { data: { sfxList: { songs: [{}, {}] } } }).raws.length, 2)
    assert.strictEqual(A.BridgeExtract('footage', { data: { clipList: { exactResults: [{}] } } }).raws.length, 1)
})

test('extract: missing data is an empty list, an API error is thrown', () => {
    assert.deepStrictEqual(plain(A.BridgeExtract('music', {})), { raws: [], total: null })
    assert.throws(() => A.BridgeExtract('music', { errors: [{ message: 'Unknown type "X".' }] }), /Artlist API: Unknown type/)
})

// ---- ids, genres, items --------------------------------------------------------------------
test('ids: artist.album.song, skipping missing parts; footage is f.<id>', () => {
    assert.strictEqual(A.BridgeItemId('music', { artistId: '614', albumId: '1460', songId: '9' }), '614.1460.9')
    assert.strictEqual(A.BridgeItemId('sfx', { artistId: 5, songId: 7 }), '5.7')
    assert.strictEqual(A.BridgeItemId('music', {}), null)
    assert.strictEqual(A.BridgeItemId('footage', { id: 288059 }), 'f.288059')
    assert.strictEqual(A.BridgeItemId('footage', {}), null)
})

test('genres come from genreCategories (music) or grandChildCategories (sfx)', () => {
    assert.deepStrictEqual(plain(A.BridgeGenres('music', { genreCategories: [{ name: 'Hip Hop' }, { name: 'Ambient' }] })), ['Hip Hop', 'Ambient'])
    assert.deepStrictEqual(plain(A.BridgeGenres('sfx', { grandChildCategories: [{ name: 'Doors & Windows' }] })), ['Doors & Windows'])
    assert.deepStrictEqual(plain(A.BridgeGenres('music', {})), [])
    assert.deepStrictEqual(plain(A.BridgeGenres('music', { genreCategories: [null, { name: '' }, { name: 'X' }] })), ['X'])
})

test('enrich adds a genres field without mutating the original', () => {
    const raw = { songId: 1, genreCategories: [{ name: 'Jazz' }] }
    const out = A.BridgeEnrich('music', raw)
    assert.deepStrictEqual(plain(out.genres), ['Jazz'])
    assert.strictEqual(raw.genres, undefined)
    const clip = { id: 3 }
    assert.strictEqual(A.BridgeEnrich('footage', clip), clip)
})

test('normalized music item', () => {
    const raw = { artistId: 1, albumId: 2, songId: 3, songName: 'Harps', artistName: 'Skygaze', albumName: 'Alb',
        durationTime: 168, nameForURL: 'harps', genreCategories: [{ name: 'Ambient' }] }
    const it = plain(A.BridgeNormalizeItem('music', raw, id => id === '1.2.3'))
    assert.deepStrictEqual(it, {
        id: '1.2.3', kind: 'music', title: 'Harps', artist: 'Skygaze', album: 'Alb', seconds: 168,
        genres: ['Ambient'], downloaded: true, pageUrl: 'https://artlist.io/royalty-free-music/song/harps/3'
    })
})

test('normalized sfx item points at /sfx/track/', () => {
    const it = A.BridgeNormalizeItem('sfx', { artistId: 1, songId: 4, songName: 'Slam', nameForURL: 'slam', durationTime: 4 }, () => false)
    assert.strictEqual(it.pageUrl, 'https://artlist.io/sfx/track/slam/4')
    assert.strictEqual(it.downloaded, false)
})

test('normalized footage item: seconds from milliseconds, formats listed', () => {
    const it = plain(A.BridgeNormalizeItem('footage', { id: 288059, clipName: 'Countryside', filmMakerDisplayName: 'Jose',
        duration: 6423, width: 4096, height: 2160, clipNameForUrl: 'countryside',
        availableFormats: [{ displayName: 'HD Preview' }, { displayName: '4K MP4' }] }, () => true))
    assert.strictEqual(it.id, 'f.288059')
    assert.strictEqual(it.seconds, 6.4)
    assert.deepStrictEqual(it.formats, ['HD Preview', '4K MP4'])
    assert.strictEqual(it.downloaded, true)
    assert.strictEqual(it.pageUrl, 'https://artlist.io/stock-footage/clip/countryside/288059')
})

test('an item without an id is never reported as downloaded', () => {
    assert.strictEqual(A.BridgeNormalizeItem('music', { songName: 'x' }, () => true).downloaded, false)
})

// ---- hosts ---------------------------------------------------------------------------------------
test('only https artlist.io hosts are allowed', () => {
    for (const ok of ['https://artlist.io/sfx', 'https://cms-public-artifacts.artlist.io/a.m3u8', 'https://search-api.artlist.io/v1/graphql'])
        assert.strictEqual(A.BridgeHostAllowed(ok), true, ok)
    for (const bad of ['http://artlist.io/', 'https://artlist.io.evil.com/', 'https://evilartlist.io/', 'https://evil.com/?artlist.io',
        'javascript:alert(1)', 'file:///c:/x', 'https://artlist.io@evil.com/', '', 'not a url'])
        assert.strictEqual(A.BridgeHostAllowed(bad), false, bad)
})

// ---- settings ---------------------------------------------------------------------------------------
test('settings: known keys keep their type', () => {
    const defaults = { concurrency: 3, categorize: true, 'folderPath.music': '' }
    assert.strictEqual(A.BridgeCheckSetting(defaults, [], 'concurrency', 5), 5)
    assert.strictEqual(A.BridgeCheckSetting(defaults, [], 'categorize', false), false)
    assert.strictEqual(A.BridgeCheckSetting(defaults, [], 'folderPath.music', 'D:\\Music'), 'D:\\Music')
    assert.throws(() => A.BridgeCheckSetting(defaults, [], 'concurrency', '5'), /must be a number/)
    assert.throws(() => A.BridgeCheckSetting(defaults, [], 'categorize', 'yes'), /must be a boolean/)
})

test('settings: unknown, prototype and denied keys are refused', () => {
    const defaults = { cliEval: false, concurrency: 3 }
    for (const k of ['nope', '__proto__', 'constructor', 'toString', 'hasOwnProperty', undefined, 5, null])
        assert.throws(() => A.BridgeCheckSetting(defaults, ['cliEval'], k, 1), /unknown setting/, String(k))
    assert.throws(() => A.BridgeCheckSetting(defaults, ['cliEval'], 'cliEval', true), /settings panel/)
})

// ---- safe JSON -------------------------------------------------------------------------------------------
test('safe json: primitives, undefined and non-finite numbers', () => {
    assert.strictEqual(A.BridgeSafeJson(5, 999), 5)
    assert.strictEqual(A.BridgeSafeJson(undefined, 999), null)
    assert.strictEqual(A.BridgeSafeJson(NaN, 999), 'NaN')
    assert.strictEqual(A.BridgeSafeJson(10n, 999), '10')
})

test('safe json: cycles, functions, Map and Set become plain data', () => {
    const o = { a: 1, f() {}, m: new Map([['k', 1]]), s: new Set([1, 2]) }
    o.self = o
    const out = plain(A.BridgeSafeJson(o, 99999))
    assert.strictEqual(out.self, '[circular]')
    assert.strictEqual(out.f, '[function f]')
    assert.deepStrictEqual(out.m, [['k', 1]])
    assert.deepStrictEqual(out.s, [1, 2])
})

test('safe json: errors keep name and message', () => {
    assert.deepStrictEqual(plain(A.BridgeSafeJson(new TypeError('bad'), 999)), { name: 'TypeError', message: 'bad' })
})

test('safe json: very deep structures are cut off', () => {
    let deep = {}
    const root = deep
    for (let i = 0; i < 20; i++) { deep.n = {}; deep = deep.n }
    assert.ok(JSON.stringify(A.BridgeSafeJson(root, 99999)).includes('[too deep]'))
})

test('safe json: big results are truncated with a preview', () => {
    const out = A.BridgeSafeJson({ text: 'x'.repeat(4000), more: 'y'.repeat(4000) }, 500)
    assert.strictEqual(out.truncated, true)
    assert.strictEqual(out.preview.length, 500)
    assert.ok(out.chars > 500)
})

test('safe json: long strings are shortened', () => {
    const out = A.BridgeSafeJson('z'.repeat(20000), 999999)
    assert.ok(out.length < 5100)
})

console.log('\n' + passed + ' passed' + (process.exitCode ? ', some FAILED' : ''))
