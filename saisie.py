from datetime import date
from qgis.core import QgsProject, QgsRectangle, QgsCoordinateTransform, QgsRasterLayer, NULL
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDockWidget, QWidget, QVBoxLayout, QLabel, QComboBox, QLineEdit, QPushButton, QHBoxLayout, QCheckBox, QProgressBar


class SaisieGreenCasa(QDockWidget):
    def __init__(self, interface):
        super().__init__("GreenCasa · Saisie rapide", interface.mainWindow())
        self.setObjectName("GreenCasaWissal")
        self.iface = interface
        self.projet = QgsProject.instance()
        self.carte = interface.mapCanvas()
        self.paires = []
        for points, contours in [("Contrôles · saisir ici", "Cadres contrôles"), ("IA · saisir ici", "Cadres IA")]:
            objets = [self.projet.mapLayersByName(n) for n in (points, contours)]
            if any(len(l) != 1 or not l[0].isValid() for l in objets):
                raise ValueError("Ouvre le projet Saisie_IA.qgz fourni dans le dernier ZIP.")
            self.paires.append(tuple(l[0] for l in objets))
        self.historique = []
        self.fid = None
        panneau = QWidget()
        self.setWidget(panneau)
        v = QVBoxLayout(panneau)
        v.setSpacing(9)
        def texte(contenu):
            w = QLabel(contenu)
            w.setWordWrap(True)
            v.addWidget(w)
            return w
        def bouton(contenu, action, bloc, style=""):
            w = QPushButton(contenu)
            w.setMinimumHeight(34)
            w.setStyleSheet(style)
            w.clicked.connect(lambda checked=False: action())
            bloc.addWidget(w)
            return w
        self.groupe = QComboBox()
        self.groupe.addItems(["1   Contrôles", "2   Échantillons IA"])
        v.addWidget(self.groupe)
        self.titre = texte("")
        self.titre.setStyleSheet("font-size:17px;font-weight:600;padding-top:4px")
        self.effectifs = texte("")
        self.progression = QProgressBar()
        self.progression.setTextVisible(False)
        self.progression.setMaximumHeight(7)
        v.addWidget(self.progression)
        texte("Source de l’image de référence")
        self.source = QLineEdit()
        self.source.setPlaceholderText("Nom de l’image ou du fournisseur")
        v.addWidget(self.source)
        texte("Date de prise de vue")
        self.date_ref = QLineEdit()
        self.date_ref.setPlaceholderText("AAAA-MM-JJ ou vide si inconnue")
        v.addWidget(self.date_ref)
        self.confirmer = QCheckBox("Image de référence vérifiée")
        v.addWidget(self.confirmer)
        texte("Observe tout le cadre bleu. Si le fond ou la date change, ajuste les champs avant de valider.")
        self.oui = bouton("1    Végétation", lambda: self.saisir(1), v, "background:#08694e;color:white;font-weight:600;border-radius:4px")
        self.non = bouton("0    Autre", lambda: self.saisir(0), v, "background:#834522;color:white;font-weight:600;border-radius:4px")
        rang = QHBoxLayout()
        v.addLayout(rang)
        self.passer = bouton("Passer", self.sauter, rang)
        self.annuler = bouton("Annuler le dernier", self.revenir, rang)
        bouton("Revoir les points sans réponse", self.demarrer, v)
        self.message = texte("")
        self.message.setMinimumHeight(64)
        v.addStretch()
        self.groupe.currentIndexChanged.connect(self.demarrer)
        self.source.textEdited.connect(lambda _: self.confirmer.setChecked(False))
        self.date_ref.textEdited.connect(lambda _: self.confirmer.setChecked(False))
        self.projet.cleared.connect(self.fermer)
        self.annuler.setEnabled(False)

    def fermer(self):
        self.close()
        self.deleteLater()

    def info(self, message, erreur=False):
        self.message.setStyleSheet("color:white;background:" + ("#93391e" if erreur else "#235766") + ";padding:8px;border-radius:4px")
        self.message.setText(message)

    def demarrer(self, *args):
        self.fid = None
        self.historique.clear()
        self.confirmer.setChecked(False)
        self.annuler.setEnabled(False)
        g = self.groupe.currentIndex()
        for i, paire in enumerate(self.paires):
            for l in paire:
                self.projet.layerTreeRoot().findLayer(l.id()).setItemVisibilityChecked(i == g)
        self.couche, self.cadres = self.paires[g]
        self.iface.setActiveLayer(self.couche)
        self.couche.removeSelection()
        self.index = [self.couche.fields().indexFromName(n) for n in ("classe", "source_ref", "date_ref")]
        if min(self.index) < 0:
            raise ValueError("La couche ne contient pas les trois champs attendus.")
        self.attente = [f.id() for f in self.couche.getFeatures() if f["classe"] == NULL]
        if g:
            self.attente.sort(key=lambda i: ((i - 1) % 40, (i - 1) // 40))
        else:
            self.attente.sort()
        self.info("Les points déjà renseignés sont ignorés. Chaque clic sur 0 ou 1 enregistre une réponse.")
        self.suivant()

    def suivant(self):
        self.fid = None
        while self.attente:
            i = self.attente.pop(0)
            f = self.couche.getFeature(i)
            if f.isValid() and f["classe"] == NULL:
                self.fid = i
                break
        comptes = [0, 0]
        for ligne in self.couche.getFeatures():
            if ligne["classe"] != NULL and ligne["classe"] in (0, 1):
                comptes[int(ligne["classe"])] += 1
        ia = self.groupe.currentIndex() == 1
        self.progression.setRange(0,200 if ia else 32)
        self.progression.setValue(sum(min(c,100) for c in comptes) if ia else sum(comptes))
        self.effectifs.setText(f"{sum(comptes)} / {self.couche.featureCount()} renseignés   •   {comptes[1]} végétation, {comptes[0]} autres")
        for w in (self.oui, self.non, self.passer):
            w.setEnabled(self.fid is not None)
        self.annuler.setEnabled(bool(self.historique))
        if not ia and sum(comptes) >= 20 and min(comptes) > 0:
            self.info("Seuil de 20 atteint. Poursuis si possible ou passe aux échantillons IA.")
        if ia and min(comptes) >= 100:
            self.info("Objectif atteint. Tu peux fermer ce panneau et lancer verifier dans VS Code.")
        if self.fid is None:
            self.titre.setText("Fin de la série")
            self.info("Série parcourue. Les points passés restent sans classe. Tu peux les revoir ou changer de groupe.")
            return
        code = f"IA · fid {self.fid}" if ia else f"C{self.fid:02d}"
        self.titre.setText(f"{code}   /   {f['nom']}")
        tr = QgsCoordinateTransform(self.couche.crs(), self.carte.mapSettings().destinationCrs(), self.projet)
        pt = tr.transform(f.geometry().asPoint())
        self.carte.setExtent(QgsRectangle(pt.x()-45, pt.y()-45, pt.x()+45, pt.y()+45))
        self.carte.zoomScale(425)
        self.carte.refresh()

    def sauter(self):
        self.info("Point laissé vide. Tu pourras le revoir plus tard.")
        self.suivant()

    def ecrire(self, fid, valeurs, attendu):
        if self.couche.isEditable() or self.cadres.isEditable():
            self.info("Enregistre les modifications en cours et désactive le crayon avant de continuer.", True)
            return False
        f = self.couche.getFeature(fid)
        if not f.isValid() or [f[k] for k in self.index] != attendu:
            self.info("Ce point a changé. Relance la série pour actualiser les réponses.", True)
            return False
        if not self.couche.startEditing():
            self.info("Impossible de modifier la couche. Vérifie les droits du fichier.", True)
            return False
        if not self.couche.changeAttributeValues(fid, dict(zip(self.index, valeurs))) or not self.couche.commitChanges():
            detail = " ".join(self.couche.commitErrors())
            self.couche.rollBack()
            self.info("Écriture impossible. " + detail, True)
            return False
        self.couche.triggerRepaint()
        return True

    def saisir(self, valeur):
        if self.fid is None:
            return
        if self.carte.isDrawing():
            self.info("Attends la fin de l’affichage de la carte.", True)
            return
        source, jour = self.source.text().strip(), self.date_ref.text().strip()
        if not source or not self.confirmer.isChecked():
            self.info("Indique la source et confirme que tu vois le bon fond de référence.", True)
            return
        if jour:
            try:
                if date.fromisoformat(jour).isoformat() != jour:
                    raise ValueError
            except ValueError:
                self.info("Date invalide. Saisis AAAA-MM-JJ ou laisse vide si la date est inconnue.", True)
                return
        f = self.couche.getFeature(self.fid)
        if not f.isValid() or f["classe"] != NULL:
            self.info("Ce point est déjà renseigné ou absent. Relance la série.", True)
            return
        tr = QgsCoordinateTransform(self.couche.crs(), self.carte.mapSettings().destinationCrs(), self.projet)
        centre = tr.transform(f.geometry().asPoint())
        if not self.carte.extent().contains(centre):
            self.info("Le point à classer n’est plus visible. Reviens dessus avant de répondre.", True)
            return
        if not any(isinstance(l, QgsRasterLayer) and l.isValid() for l in self.carte.layers()):
            self.info("Affiche une image de référence dans la carte avant de répondre.", True)
            return
        avant = [f[k] for k in self.index]
        apres = [valeur, source, jour]
        if self.ecrire(self.fid, apres, avant):
            self.historique.append((self.fid, avant, apres))
            self.info(f"Point {self.fid} enregistré. La carte passe au suivant.")
            self.suivant()

    def revenir(self):
        if not self.historique:
            return
        i, avant, apres = self.historique[-1]
        if self.ecrire(i, avant, apres):
            self.historique.pop()
            if self.fid is not None:
                self.attente.insert(0, self.fid)
            self.attente.insert(0, i)
            self.info("Dernière réponse annulée. Tu peux reprendre ce point.")
            self.suivant()


def ouvrir_greencasa(interface):
    ancien = interface.mainWindow().findChild(QDockWidget, "GreenCasaWissal")
    if ancien:
        ancien.setObjectName("AncienneSaisie")
        ancien.fermer()
    panneau = SaisieGreenCasa(interface)
    interface.addDockWidget(Qt.RightDockWidgetArea, panneau)
    panneau.show()
    panneau.demarrer()
    return panneau


saisie_gc = ouvrir_greencasa(iface)
