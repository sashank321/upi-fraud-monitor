// Hindi and Telugu wording needs a check by native speakers before use outside the simulator.
export const pictures = {
  elephant: ["🐘", "elephant", "हाथी", "ఏనుగు"], cow: ["🐄", "cow", "गाय", "ఆవు"], monkey: ["🐒", "monkey", "बंदर", "కోతి"], fish: ["🐟", "fish", "मछली", "చేప"],
  hen: ["🐓", "hen", "मुर्गी", "కోడి"], moon: ["🌙", "moon", "चाँद", "చందమామ"], sun: ["☀️", "sun", "सूरज", "సూర్యుడు"], star: ["⭐", "star", "तारा", "నక్షత్రం"],
  tree: ["🌳", "tree", "पेड़", "చెట్టు"], rose: ["🌹", "rose", "गुलाब", "గులాబీ"], banana: ["🍌", "banana", "केला", "అరటిపండు"], apple: ["🍎", "apple", "सेब", "ఆపిల్"],
  grapes: ["🍇", "grapes", "अंगूर", "ద్రాక్ష"], chilli: ["🌶️", "chilli", "मिर्च", "మిరపకాయ"], bicycle: ["🚲", "bicycle", "साइकिल", "సైకిల్"], bus: ["🚌", "bus", "बस", "బస్సు"],
  tractor: ["🚜", "tractor", "ट्रैक्टर", "ట్రాక్టర్"], ball: ["⚽", "ball", "गेंद", "బంతి"], key: ["🔑", "key", "चाबी", "తాళంచెవి"], umbrella: ["☂️", "umbrella", "छाता", "గొడుగు"],
  bell: ["🔔", "bell", "घंटी", "గంట"], house: ["🏠", "house", "घर", "ఇల్లు"], book: ["📖", "book", "किताब", "పుస్తకం"], glasses: ["👓", "glasses", "चश्मा", "కళ్లద్దాలు"],
};
const column = { en: 1, hi: 2, te: 3 };
export const signName = (sign, language) => `${pictures[sign.picture]?.[column[language]] || sign.picture} ${sign.number}`;

export const shopWords = {
  en: { sign: "Today’s shop sign", signSay: "Today’s shop sign is {sign}.", signHow: "Is your phone away from you? Look for this sign on the customer’s “Payment sent” screen.", signWrong: "The customer’s sign is different",
    show: "Show this to the shopkeeper", showNote: "The shopkeeper has the same sign today.", now: "Time now",
    helpers: "Helper phones", helpersHow: "A family member or worker can hear payments arrive on their own phone. They cannot see your balance or send money.", add: "Add a helper’s phone", code: "Tell this code only to your helper.", codeHow: "On their phone, open {address} and enter this code. It works once, for 10 minutes.",
    remove: "Remove", removeSure: "Remove {name}?", noHelpers: "No helper phones yet.",
    join: "Help at a shop", joinHow: "Ask the shop owner for the 6-number code.", joinCode: "Code from the shop owner", joinName: "Your name", joinGo: "Start helping", helping: "You are helping at {shop}", arrived: "Payments received", none: "No payments in the last 24 hours.", leave: "Stop helping", helperNote: "This phone can see payments arrive. It cannot see the balance or send money.",
    practise: "Practise spotting scams", practiseShort: "6 short stories, 2 minutes" },
  hi: { sign: "आज का दुकान निशान", signSay: "आज का दुकान निशान है {sign}।", signHow: "फ़ोन पास में नहीं है? ग्राहक की “पैसा भेज दिया” स्क्रीन पर यही निशान देखिए।", signWrong: "ग्राहक का निशान अलग है",
    show: "यह दुकानदार को दिखाइए", showNote: "दुकानदार के पास आज यही निशान है।", now: "अभी का समय",
    helpers: "मददगार के फ़ोन", helpersHow: "घर का सदस्य या कर्मचारी अपने फ़ोन पर भुगतान आने की आवाज़ सुन सकता है। वे आपका बैलेंस नहीं देख सकते और पैसे नहीं भेज सकते।", add: "मददगार का फ़ोन जोड़ें", code: "यह कोड सिर्फ़ अपने मददगार को बताइए।", codeHow: "उनके फ़ोन पर {address} खोलिए और यह कोड डालिए। यह एक बार, 10 मिनट तक चलेगा।",
    remove: "हटाएँ", removeSure: "{name} को हटाना है?", noHelpers: "अभी कोई मददगार फ़ोन नहीं।",
    join: "दुकान में मदद करें", joinHow: "दुकान के मालिक से 6 अंकों का कोड पूछिए।", joinCode: "मालिक का दिया कोड", joinName: "आपका नाम", joinGo: "मदद शुरू करें", helping: "आप {shop} में मदद कर रहे हैं", arrived: "मिले हुए भुगतान", none: "पिछले 24 घंटे में कोई भुगतान नहीं।", leave: "मदद बंद करें", helperNote: "यह फ़ोन भुगतान आना देख सकता है। बैलेंस नहीं देख सकता और पैसे नहीं भेज सकता।",
    practise: "ठगी पहचानने का अभ्यास", practiseShort: "6 छोटी कहानियाँ, 2 मिनट" },
  te: { sign: "ఈరోజు దుకాణం గుర్తు", signSay: "ఈరోజు దుకాణం గుర్తు {sign}.", signHow: "ఫోన్ మీ దగ్గర లేదా? కస్టమర్ “డబ్బు పంపాం” స్క్రీన్‌లో ఇదే గుర్తు ఉందో చూడండి.", signWrong: "కస్టమర్ గుర్తు వేరుగా ఉంది",
    show: "దీన్ని దుకాణదారుకి చూపించండి", showNote: "ఈరోజు దుకాణదారు దగ్గర ఇదే గుర్తు ఉంది.", now: "ఇప్పటి సమయం",
    helpers: "సహాయకుల ఫోన్లు", helpersHow: "కుటుంబ సభ్యులు లేదా పనివారు తమ ఫోన్‌లో చెల్లింపులు వచ్చినప్పుడు వినవచ్చు. వారు మీ బ్యాలెన్స్ చూడలేరు, డబ్బు పంపలేరు.", add: "సహాయకుల ఫోన్ చేర్చండి", code: "ఈ కోడ్ మీ సహాయకులకు మాత్రమే చెప్పండి.", codeHow: "వారి ఫోన్‌లో {address} తెరిచి ఈ కోడ్ ఇవ్వండి. ఇది ఒక్కసారి, 10 నిమిషాలు పనిచేస్తుంది.",
    remove: "తీసేయండి", removeSure: "{name} ని తీసేయాలా?", noHelpers: "ఇంకా సహాయకుల ఫోన్లు లేవు.",
    join: "దుకాణంలో సహాయం చేయండి", joinHow: "దుకాణం యజమానిని 6 అంకెల కోడ్ అడగండి.", joinCode: "యజమాని ఇచ్చిన కోడ్", joinName: "మీ పేరు", joinGo: "సహాయం మొదలుపెట్టండి", helping: "మీరు {shop} లో సహాయం చేస్తున్నారు", arrived: "వచ్చిన చెల్లింపులు", none: "గత 24 గంటల్లో చెల్లింపులు లేవు.", leave: "సహాయం ఆపండి", helperNote: "ఈ ఫోన్ చెల్లింపులు రావడం చూడగలదు. బ్యాలెన్స్ చూడలేదు, డబ్బు పంపలేదు.",
    practise: "మోసాలు గుర్తించే అభ్యాసం", practiseShort: "6 చిన్న కథలు, 2 నిమిషాలు" },
};
