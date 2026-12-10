# coding: utf8
'''
Easy to remember passwords for people without a password manager: three common French
words, e.g. "pomme-nuage-velo". Words have no accents, so they're easy to type anywhere.

With about 1000 words, three of them give about 30 bits of randomness. That is plenty against
guessing on the site (logins are throttled) and the passwords are stored with PBKDF2.
'''
import secrets

WORDS = sorted(set('''
abeille abricot acier action adresse affiche agneau aigle aiguille aile aimant aire alarme album
algue allee amande ami amour ampoule ananas ancre ane ange anneau annee antenne appel arbre arc
arche argent armoire arome arrosoir artiste asperge atelier atlas atome auberge aube autruche
avenir avion avoine azur
badge bagage bague baguette baie bain balade balai balcon baleine balle ballon banane banc bande
banjo banque baobab barbe barque barre bassin bateau baton bazar beignet belette berceau berger
beurre biche bijou billard bille biscuit bison bocal bois boite bol bonbon bonnet bord bouche
bougie bouleau bouquet bourgeon bouteille bouton boxe bracelet branche bras brebis brioche brise
brosse brouette brume bulle bureau buisson buffet bus
cabane cacao cactus cadeau cadre cahier caillou caisse calcul calme camion canard canoe canape
capitaine capuche caramel carnet carotte carre carte cascade casque castor cerf cerise chaise
chalet chameau champ chanson chapeau charbon chariot chat chateau chaton chaussette chemin
chemise chene chenille cheval cheveu chevre chien chiffre chocolat chou cidre ciel cigale
cinema cirque citron citrouille clairon classe clavier clef cloche clown cochon coffre colibri
colline colombe comete compas concert confiture copain coquille corbeau corde cornichon costume
coton coude couleur coupe courage courgette couronne cousin coussin couteau crabe craie crayon
creme crepe criquet crocodile croissant cuillere cuisine cygne
dauphin degre dent dessin diamant dimanche dindon disque doigt domino dragon drapeau duvet
eau echarpe echelle eclair ecole ecureuil ecran effort elan elephant encre enfant enigme envol
epice epine eponge equipe escalier escargot espace etoile etang ete etoffe eventail
facteur famille farine fauteuil fenetre ferme festin feuille fevrier ficelle figue fil flamme
flan fleche fleur fleuve flocon flute foin fontaine foret forme fouet four fourmi fraise
framboise frelon frere fromage fruit fusee
galet gant garage gateau gazelle gazon gilet girafe glace gland globe gomme gorille goutte
graine grange grappe grenier grenouille grille griotte grotte groupe guitare
hamac hamster haricot harpe herisson heron hibou hiver homard horloge hotel houx hublot huile
huitre
igloo ile image indice insecte iris
jambe jardin jeudi jeton jonquille journal joyau judo jupe jus
kayak kiwi koala
lac laine lait laitue lampe langue lapin lavande legume lettre levier lezard libellule lierre
lilas limace lime lion lit livre loup loupe lucane lune lundi lutin
madame magie mai maillot main maison mandarine manege manteau marche mardi mare marin marmotte
marron matin mazurka melon menthe mer merle mesange meteo meuble miel mimosa miroir moineau
montagne montre morue moto mouche mouette moulin mousse mouton muguet mur musique myrtille
nappe navet navire neige nectar nid noisette noix nombre nougat nuage nuit
oasis ocean odeur oeuf oie oignon oiseau olive ombre ongle orage orange orchestre oreille
orge orgue ortie otarie ours outil ouvrage
pain palais palmier pantalon panda papillon paquet parc parapluie passage pastel patate patin
paume pays peche peigne pelle pendule perle perroquet pepin phare piano pied pierre pigeon
pinceau pingouin pipeau pirate piscine piste pivert placard plage planche planete plante plat
plume pluie poche poele poire poireau pois poisson poivre pomme pompier pont porte portail
potager poterie poule poulpe poupee prairie prune puzzle pyjama
quai quartier quille
racine radeau radis raisin rameau rampe rateau rayon recette renard requin rideau riviere
riz robot rocher roi roman ronde rose roseau roue rouleau route rubis ruban ruche ruisseau
sable sabot sac safran salade samedi sandale sapin sardine saumon sauge saule savon scooter
seau secret seigle sel semaine serpent serre sifflet signe singe sirop ski soleil sommet soupe
source souris stylo sucre sureau
table tableau tambour tante tapis tarte tasse taupe taureau tempete temps tente terrasse terre
theatre thym tigre tilleul timbre tiroir toile tomate tonneau tortue toucan toupie tour tracteur
train trefle tresor tricot trompette tronc tulipe tunnel
univers usine
vache vague valise vallee vanille vapeur velo vendredi vent verger vernis verre veste village
ville violon vipere vitrail vitre voile voilier volcan voyage
wagon
yaourt
zebre zeste
accordeon aquarium arcade armure assiette astre aventure avocat balise bambou banquise baril
barrage bascule bateleur bavoir bermuda betterave bibelot biberon bicyclette bidon bobine bocage
bonhomme bosquet bottine bouee bouilloire boulanger boussole brique brocoli broderie brouillard
bruyere bulldozer cabas cachette cadran cafetiere calendrier calepin camelia camomille campagne
canal canari canif capsule carafe caravane carillon carrosse cartable casserole cassis cerceau
cerfeuil chaland chambre chandelle chardon charrette chataigne chevalet cheminee chignon
chouette ciboulette cigogne cinq citadelle clairiere clementine clocher coccinelle cocotte
colis collier comptoir concombre console coquelicot corail corbeille cordon cornet cosmos
cotelette coucou courant courrier cravate crocus cruche cueillette cumin cyclone
dahlia dalle danse dattier delta desert digue dinosaure diplome dolmen dortoir douane dune
ebene echalote ecluse ecorce edredon eglantine embarcadere encrier enclos entrepot epinard
equerre erable escabeau escrime esquimau estrade etable etagere etincelle etui eucalyptus
falaise fanfare fanion farandole faucon fenouil fermier feutre fiacre filet flacon flamant
flambeau flaque fleuret foulard fourchette fourneau fresque friandise frigo fronde fumee
gaufre gazette gendarme genet geranium girouette glacier glycine goeland gondole
gouache gourde grelot griffon grillon groseille grue guepe guirlande gymnase
hangar harmonica hautbois hirondelle hochet horizon hortensia hotte houblon iceberg
igname ivoire jacinthe jaguar jasmin javelot jockey jongleur jumelle kangourou kimono kiosque
lagune lampion lanterne lasso lavoir lentille lessive lettre libraire licorne limonade linotte
lombric losange lotus louche loutre luciole lustre luzerne
macaron magnolia manivelle manche mangue marelle margelle marguerite marmite marteau masque
massif matelas medaille melodie meringue merveille metronome microbe migrateur mirabelle
mitaine mobile moissonneuse molaire mollet momie monocle mosaique mouchoir moufle moustique
muscade museau musette mustang
narcisse natte nenuphar noisetier nomade nounours nymphe
oeillet ombrelle opale orchidee origami ornement orteil ourson ouragan
pagaie paille palette palourde pamplemousse panier panneau panorama papaye paravent parchemin
parfum passerelle pasteque patisserie pavot pelote pelouse peluche penderie pepite perchoir
perdrix pervenche petale petanque peuplier pieuvre pinson pirogue pistache placette planeur
plateau plongeon pochette poivron polka pommade pompon potiron poudre poulailler poussin
prisme profiterole puits pupitre
quetsche quiche radar raquette ravioli recif refuge reglisse remorque renne reveil rhubarbe
rivage roitelet romarin roseraie rossignol roulotte rucher
sablier sacoche saladier salamandre salon sanglier saphir sarbacane sarcelle satellite sauterelle
scarabee scie sentier serviette sextant silex sirene skate soucoupe soufflet sonnette sorbet
spatule sphinx squelette statue sucette sultan sureau sycomore
tabouret taille tamis tandem tapioca tartine teckel telescope tenaille terrier tetard
theiere thermos tipi tisane toboggan toiture tondeuse topaze torchon tornade torrent totem
tournesol trampoline traineau trapeze treteau tribu trombone troupeau truffe truite tuba tuile
turban turquoise
ukulele valse varan vasque veilleuse velours ventouse verveine viaduc vigne violette virgule
vitamine voltige vortex xylophone yack zephyr zinnia
'''.split()))


def generate_password(word_count=3):
    return '-'.join(secrets.choice(WORDS) for _ in range(word_count))
