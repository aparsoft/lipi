# hindi_freq.txt

123,099 Hindi words with their counts, one `word count` per line, most frequent first.

| | |
|---|---|
| Source | [IndicCorp v2](https://huggingface.co/datasets/ai4bharat/IndicCorpV2), Hindi, by AI4Bharat |
| Licence | CC0-1.0 (public domain). The dataset's README: "All the datasets created as part of this work will be released under a CC-0 license" |
| Read on | 25 December 2026 |
| Read | The first 500 MB of each of `data/hi-1.txt`, `hi-2.txt` and `hi-3.txt`: 112.6 million Hindi words |
| Kept | Words used 5 times or more, after the cleaning below. The corpus text is not shipped |

Cleaning (`clean_counter` in `tools/build_frequency_lexicon.py`): a wrong entry would
protect a damaged word, so these are dropped:

- spellings that no Hindi word has, such as a word that starts with a vowel sign;
- pieces of split words that end in a halant, except real ones such as `अर्थात्`;
- rare words that are a common word with one part typed twice, such as `कका`;
- rare words that are a common word with `ि` or `र्` in the wrong place, such as `पुलसि`
  and `सावर्जनिक`.

The corpus is news and web text. The list therefore has names and some spelling
mistakes, and it lacks some textbook words. `src/lipi/_lexicon.py` adds textbook words
by hand.

Build a list the same way with the command in `tools/build_frequency_lexicon.py`. The
shipped list was counted shard by shard, and a word used fewer than 3 times in one shard
was not counted for that shard, so counts of rare words can differ a little.
