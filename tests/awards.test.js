const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ejs = require('ejs');
const { isImdbId, safeJsonForScript } = require('../validators');
const templatePath = path.join(__dirname, '../views/index.ejs');
const template = fs.readFileSync(templatePath, 'utf8');
// Exercise the actual pure functions kept in EJS; no browser test framework or duplicate implementation.
const source = template.split('/* Award presentation helpers: pure, display-only; exercised directly by tests. */')[1].split('/* End award presentation helpers. */')[0];
const { awardCeremony, awardOrdinal, awardLabel, awardRows, awardPresentations, AWARD_ORDER, awardIsTitleLevel, awardSlots, AWARD_FILM_ORDER } = vm.runInNewContext(source + '; ({ awardCeremony, awardOrdinal, awardLabel, awardRows, awardPresentations, AWARD_ORDER, awardIsTitleLevel, awardSlots, AWARD_FILM_ORDER })');
const dataset = require('../oscar-nominations.json');
const record = (category, nominees = [], extra = {}) => ({ category, year: '1972', nominees, movies: [{ title: 'Example Film' }], won: false, ...extra });
function render(movie) {
    return ejs.render(template, { movie: { Type: 'movie', Title: 'Example Film', Poster: 'N/A', Scores: [], Ratings: [], Oscars: [], ...movie }, error: null, searchMode: false, backToResults: null, maxSearchYear: 2031, formatWatchTime: () => '', isImdbId, safeJsonForScript }, { filename: templatePath });
}

describe('Oscar ceremony context', () => {
    test.each([
        ['1972', 45, 1973], ['2023', 96, 2024], ['2025', 98, 2026], ['1934', 7, 1935],
        ['1927/28', 1, 1929], ['1928/29', 2, 1930], ['1932/33', 6, 1934], ['1999/00', 73, 2001]
    ])('%s eligibility year derives ceremony %s in %s', (year, number, ceremonyYear) => {
        expect(awardCeremony(year)).toMatchObject({ number, year: ceremonyYear });
    });
    test.each(['unknown', '1933', '1927/30', '1927/1928', '<b>2023</b>', '', null])('falls back safely for %s', value => {
        expect(awardCeremony(value)).toMatchObject({ number: null, year: null, text: String(value ?? '').trim() });
    });
    test('all real dataset year strings are recognized', () => {
        for (const year of new Set(dataset.map(row => row.year))) expect(awardCeremony(year).number).toBeGreaterThan(0);
    });
    test.each([[1,'1st'],[2,'2nd'],[3,'3rd'],[11,'11th'],[12,'12th'],[13,'13th'],[21,'21st'],[96,'96th']])('formats ordinal %s', (n, text) => expect(awardOrdinal(n)).toBe(text));
});

describe('Oscar grouping, counts, labels, and ordering', () => {
    test('counts records rather than groups and suppresses normalized film titles', () => {
        const records = [record('Best Picture', [' EXAMPLE   FILM '], { won: true }), record('Best Supporting Actor', ['One Person']), record('Best Supporting Actor', ['Two People'])];
        const [card] = awardPresentations({ Title: 'Example Film', Oscars: records });
        expect(card.summary).toBe('1 win · 3 nominations');
        expect(card.sections[0].rows[0].values).toEqual([]);
        expect(card.sections[1]).toMatchObject({ count: 2, rows: [{ count: 2, values: ['One Person','Two People'] }] });
    });
    test('Godfather has 3 wins and 10 total nominations, with three supporting actors grouped once', () => {
        const records = dataset.filter(row => row.movies.some(m => m.imdb_id === 'tt0068646'));
        const [card] = awardPresentations({ Title: 'The Godfather', Oscars: records });
        expect(card.summary).toBe('3 wins · 10 nominations');
        const supporting = card.sections[1].rows.filter(row => row.category === 'Best Supporting Actor');
        expect(supporting).toHaveLength(1); expect(supporting[0].values).toHaveLength(3); expect(card.nominations).toBe(7);
    });
    test('separates years and orders them without changing the records', () => {
        const records = [record('Best Actor', ['Actor'], { year: '2023', won: true }), record('Best Picture', ['Example Film'], { year: '1972' })];
        const original = JSON.stringify(records);
        const cards = awardPresentations({ Title: 'Example Film', Oscars: records });
        expect(cards.map(c => c.year)).toEqual(['1972', '2023']); expect(cards.map(c => c.summary)).toEqual(['0 wins · 1 nomination','1 win · 1 nomination']);
        expect(JSON.stringify(records)).toBe(original);
    });
    test('has a canonical order for every current dataset category', () => {
        for (const category of new Set(dataset.map(row => row.category))) expect(AWARD_ORDER).toContain(category);
        expect(new Set(AWARD_ORDER).size).toBe(AWARD_ORDER.length);
    });
    test('applies the same canonical order for wins and nominations; unknowns remain last in data order', () => {
        const categories = ['Future Z', 'Best Casting', 'Best Supporting Actor', 'Future A', 'Best Director', 'Best Picture'];
        const expected = ['Best Picture','Best Director','Best Supporting Actor','Best Casting','Future Z','Future A'];
        for (const won of [true, false]) {
            const [card] = awardPresentations({ Title: 'Example Film', Oscars: categories.map(category => record(category, [], { won })) });
            expect(card.sections[0].rows.map(row => row.category)).toEqual(expected);
        }
    });
    test.each([
        ['Best Cinematography (Color)','Best Cinematography'], ['Best Production Design (Color)','Best Production Design'],
        ['Best Costume Design (Color)','Best Costume Design'], ['Best Live Action Short (Color)','Best Live Action Short'],
        ['Best Live Action Short (Comedy or One Reel or Regular)','Best Live Action Short'],
        ['Best Cinematography (Black and White)','Best Cinematography (Black and White)'],
        ['Unique and Artistic Production','Unique and Artistic Production'], ['Best Casting','Best Casting'], ['Unknown category','Unknown category']
    ])('maps %s to %s', (raw, label) => expect(awardLabel(raw)).toBe(label));
    test('retains raw category distinctions even when display labels are equal', () => {
        const rows = awardRows([record('Best Live Action Short (Color)'), record('Best Live Action Short (Comedy or One Reel or Regular)')], 'Example Film');
        expect(rows).toHaveLength(2);
    });
    test('marks song values as titles, deduplicates names, and handles missing nominees', () => {
        expect(awardRows([record('Best Original Song', ['A Song'])], 'Example Film')[0]).toMatchObject({ song: true, values: ['A Song'] });
        expect(awardRows([record('Best Actor', ['Same Name',' Same  Name ', '', null])], 'Example Film')[0].values).toEqual(['Same Name']);
        expect(awardRows([{ category: 'Best Casting' }], 'Example Film')[0].values).toEqual([]);
    });
});

describe('Shared award component rendering (F0: withheld from initial SSR HTML)', () => {
    test('omits all award blocks from initial HTML even when records exist', () => {
        expect(render({})).not.toContain('class="award-card"');
        const html = render({ Oscars: [record('Best Actor', ['Actor'])] });
        expect(html).not.toContain('class="award-card"');
        expect(html).not.toContain('0 wins · 1 nomination');
        expect(html).toContain('id="ratingsContent"');
    });
    test('awardPresentations preserves singular grammar, song styling, and escaped data', () => {
        const [card] = awardPresentations({ Title: 'Example Film', Oscars: [record('Best Actor', ['<img src=x>'], { won: true }), record('Best Original Song', ['A Song'])] });
        expect(card.summary).toBe('1 win · 2 nominations');
        expect(card.sections[1].rows[0]).toMatchObject({ song: true, values: ['A Song'] });
        const html = render({ Oscars: [record('Best Actor', ['<img src=x>'], { won: true }), record('Best Original Song', ['A Song'])] });
        expect(html).not.toContain('<img src=x>');
        expect(html).not.toContain('aria-label="Oscar wins"');
    });
    test('collapses only long non-winning category lists in award data while initial HTML stays sealed', () => {
        const categories = ['Best Picture','Best Director','Best Actor','Best Actress','Best Supporting Actor','Best Supporting Actress','Best Casting'];
        const [nomCard] = awardPresentations({ Title: 'Example Film', Oscars: categories.map(category => record(category)) });
        expect(nomCard.sections[0].slots[0].rows).toHaveLength(7);
        const [winCard] = awardPresentations({ Title: 'Example Film', Oscars: categories.map(category => record(category, [], { won: true })) });
        expect(winCard.sections[0].kind).toBe('wins');
        expect(render({ Oscars: categories.map(category => record(category)) })).not.toContain('Show all 7 categories');
    });
    test('uses the same component for Emmys and never invents unknown counts or category status', () => {
        const cards = awardPresentations({ Type: 'series', Title: 'Show', Emmys: { wins: 12, nominations: null, source: 'OMDb' } });
        expect(cards[0].summary).toBe('12 wins'); expect(cards[0].sections).toHaveLength(0);
        const [recorded] = awardPresentations({ Type: 'series', Title: 'Show', Emmys: { wins: 2, nominations: 3, source: 'Wikidata', recorded: true, categories: ['Drama','Direction'] } });
        expect(recorded.summary).toBe('2 wins · 5 nominations');
        expect(recorded.sections[0].heading).toBe('Recorded categories');
        expect(render({ Type: 'series', Emmys: { wins: 2, nominations: 3, source: 'Wikidata', recorded: true, categories: ['Drama','Direction'] } })).not.toContain('data-award-body="emmys"');
    });
    test('retains known Emmy categories using shared grouping/order and states', () => {
        const [card] = awardPresentations({ Type:'series', Title:'Show', Emmys:{ wins:2, nominations:3, source:'Fixture', winCategories:['Best Director','Best Director'], nominationCategories:['Best Actor'] } });
        expect(card.sections[0].rows).toHaveLength(1); expect(card.sections[0].rows[0].count).toBe(2); expect(card.sections[1].heading).toBe('Nominations');
    });
});


describe('Film/show classification and slots', () => {
    const viewed = { Title: 'Provider translation', imdbID: 'tt1234567', tmdb_id: 42 };
    const nomination = (category, title, nominees, extra = {}) => ({ category, year: '2023', movies: [{ title, imdb_id: 'tt1234567', tmdb_id: 42 }], nominees, won: false, ...extra });
    test.each([
        ['Nǎi Nai & Wài Pó', ['NAI NAI WAI PO']],
        ['Les Misérables', ['les miserables']],
        ["Howards End!", ["HOWARD'S END"]]
    ])('matches dataset title %s, ignoring the external display title', (title, nominees) => {
        expect(awardIsTitleLevel(nomination('Best Documentary Short', title, nominees), viewed)).toBe(true);
    });
    test('requires a matching identifier; either IMDb or TMDB can establish identity', () => {
        const row = nomination('Best Picture', 'Dataset title', ['Dataset title']);
        expect(awardIsTitleLevel(row, { imdbID: 'tt9999999' })).toBe(false);
        expect(awardIsTitleLevel(row, { tmdbId: '42' })).toBe(true);
        expect(awardIsTitleLevel({ ...row, movies: [{title:'Dataset title'}] }, viewed)).toBe(false);
    });
    test('keeps equal-title songs and legacy music awards in cast and crew', () => {
        expect(awardIsTitleLevel(nomination('Best Original Song', 'Train Dreams', ['Train Dreams']), viewed)).toBe(false);
        expect(awardIsTitleLevel(nomination('Best Score', 'A Movie', ['A Movie']), viewed)).toBe(false);
        const train = dataset.find(row => row.category === 'Best Original Song' && row.year === '2025' && row.nominees.includes('Train Dreams'));
        expect(awardIsTitleLevel(train, { imdbID: train.movies[0].imdb_id })).toBe(false);
        const html = render({ Title: 'Train Dreams', imdbID: train.movies[0].imdb_id, Oscars: [train] });
        expect(html).not.toContain('Train Dreams”');
        expect(awardSlots([train], { Title: 'Train Dreams', imdbID: train.movies[0].imdb_id })[0].label).toBe('Cast and crew');
    });
    test.each([{movies:[]}, {movies:[{ title:'Film', imdb_id:'tt1234567' }, { title:'Other film', imdb_id:'tt7654321' }]}])('defaults ambiguous movie collections to crew without throwing', ({movies}) => {
        expect(awardIsTitleLevel({category:'Best Picture',movies,nominees:['Film']}, viewed)).toBe(false);
    });
    test('omits empty slots: film-only shorts and people-only films', () => {
        const short = nomination('Best Animated Short', 'Short Film', ['Short Film'], {won:true});
        expect(awardSlots([short], { Title:'Short Film',imdbID:'tt1234567' }).map(s => s.label)).toEqual(['The film']);
        expect(awardSlots([nomination('Best Actor','Film',['Actor'])], { Title:'Film',imdbID:'tt1234567' }).map(s => s.label)).toEqual(['Cast and crew']);
        expect(render({ Title:'Short Film',imdbID:'tt1234567',Oscars:[short] })).not.toContain('class="award-card"');
    });
    test('orders multiple film awards, then legacy film awards in data order', () => {
        const categories=['Legacy Z','Best Animated Feature','Unique and Artistic Production','Best Picture','Best International Feature Film','Legacy A'];
        const slots=awardSlots(categories.map(category=>nomination(category,'Film',['Film'],{won:true})), viewed);
        expect(slots).toHaveLength(1);
        expect(slots[0].rows.map(row=>row.category)).toEqual(['Best Picture','Best International Feature Film','Best Animated Feature','Legacy Z','Unique and Artistic Production','Legacy A']);
        expect(AWARD_FILM_ORDER.slice(0,6)).toEqual(['Best Picture','Best International Feature Film','Best Animated Feature','Best Documentary Feature','Best Documentary Short','Best Animated Short']);
    });
    test('preserves record counts and existing grouped crew order', () => {
        const rows=[nomination('Best Picture','Film',['Film'],{won:true}),nomination('Best Actor','Film',['Actor'],{won:true}),nomination('Best Supporting Actor','Film',['Person A']),nomination('Best Supporting Actor','Film',['Person B'])];
        const [card]=awardPresentations({...viewed,Oscars:rows});
        expect(card.summary).toBe('2 wins · 4 nominations'); expect(card.sections.map(s=>s.count)).toEqual([2,2]);
        expect(card.sections[0].slots.map(s=>s.kind)).toEqual(['film','people']);
        expect(card.sections[1].slots[0].rows[0]).toMatchObject({count:2,values:['Person A','Person B']});
        for(const section of card.sections)expect(section.rows.reduce((n,r)=>n+r.count,0)).toBe(section.count);
    });
    test('film slots never collapse; the six-row limit counts crew categories only', () => {
        const filmRows=AWARD_FILM_ORDER.map(category=>nomination(category,'Film',['Film']));
        const onlyFilm=awardSlots(filmRows, viewed); expect(onlyFilm).toHaveLength(1); expect(onlyFilm[0].kind).toBe('film');
        const crew=['Best Actor','Best Actress','Best Director','Best Casting','Best Supporting Actor','Best Supporting Actress','Best Film Editing'].map(category=>nomination(category,'Film',['A Person']));
        const both=awardSlots([...filmRows,...crew], viewed); expect(both[1].rows).toHaveLength(7);
        expect(render({...viewed,Oscars:[...filmRows,...crew]})).not.toContain('Show all 7 categories');
    });
    test('renders legacy categories, Best Casting, accessible band/chip labels, and escaped text', () => {
        const html=render({...viewed,Oscars:[nomination('Unique and Artistic Production','Film',['Film'],{won:true}),nomination('Best Picture','Film',['Film']),nomination('Best Casting','Film',['<img src=x>'])]});
        expect(html).not.toContain('Best Casting'); expect(html).not.toContain('<img src=x>');
        expect(awardSlots([nomination('Best Casting','Film',['<img src=x>'])], viewed)[0].rows[0].values).toEqual(['<img src=x>']);
    });
    test('classifies Emmy series categories via a narrow allowlist when nominee fields are absent', () => {
        for(const category of ['Outstanding Drama Series','Outstanding Comedy Series','Outstanding Limited or Anthology Series','Primetime Emmy Award for Outstanding Drama Series (2023)'])expect(awardIsTitleLevel({category},viewed,'emmys')).toBe(true);
        for(const category of ['Outstanding Lead Actor in a Drama Series','Unknown Series Award','Outstanding Directing (2024)'])expect(awardIsTitleLevel({category},viewed,'emmys')).toBe(false);
        // Structured Emmy records, if provided later, use the same identity rule.
        expect(awardIsTitleLevel(nomination('Some future series category','Show',['Show']),viewed,'emmys')).toBe(true);
    });
    test('the same shared renderer splits Emmys without inventing win/category associations', () => {
        const [card]=awardPresentations({Title:'Show',Type:'series',Emmys:{wins:2,nominations:3,source:'Wikidata',recorded:true,categories:['Outstanding Drama Series (2023)','Outstanding Directing (2024)']}});
        expect(card.summary).toBe('2 wins · 5 nominations');
        expect(card.sections[0].slots.map(s => s.label)).toEqual(['The show', 'Cast and crew']);
        expect(render({Type:'series',Emmys:{wins:2,nominations:3,source:'Wikidata',recorded:true,categories:['Outstanding Drama Series (2023)','Outstanding Directing (2024)']}})).not.toContain('data-award-body="emmys"');
    });
});
