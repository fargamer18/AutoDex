# Roadmap

1. **Pilot:** 24 vehicles end to end. Goal: learn whether Commons data supports generation-level recognition.
2. **Scale to 500 classes.** Build the class list from Wikidata, weighted to GCC and common vehicles. Needs disk space and days of
   polite crawling. Then distillation, pruning only if size or latency requires it, and INT8 if accuracy holds.
3. **Street test set** from our own photos; calibrate on it.
4. **Plate detector** for blurring on the phone. Open Images has a registration-plate class; check its licence first.
5. **Android V1:** camera, Pokedex, garage, cards, corrections, donation link.
6. **ARM64 deployment:** real-hardware benchmark, load test, memory limits, backup and restore drill.
7. **Later:** offline recognition, 10,000+ classes (a retrieval head may scale better than softmax), measured rarity.
