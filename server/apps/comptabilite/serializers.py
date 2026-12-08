from rest_framework import serializers
from .models import (
    SectionComptable,
    LigneComptable,
    Mouvement,
    RubriqueEncaisseParent,
    RubriqueEncaisse,
    MouvementEncaisse,
    DetailMontantEncaisse,
)


class SectionComptableSerializer(serializers.ModelSerializer):
    """
    Serializer pour le modèle SectionComptable (Sections A à E, etc.).
    """
    sens_libelle = serializers.CharField(source="get_sens_display", read_only=True)

    class Meta:
        model = SectionComptable
        fields = [
            "id",
            "code",
            "libelle",
            "sens",
            "sens_libelle",
            "actif",
            "ordre",
        ]
        read_only_fields = ["id", "sens_libelle"]


class LigneComptableParentSerializer(serializers.ModelSerializer):
    """
    Représentation allégée de la ligne parente (ex: sous-section B1, B2, etc.).
    """
    class Meta:
        model = LigneComptable
        fields = [
            "id",
            "menu_sub",
            "compte",
            "libelle",
        ]


class LigneComptableSerializer(serializers.ModelSerializer):
    """
    Serializer complet pour LigneComptable.
    Enrichit chaque ligne avec le contexte de sa section et de sa ligne parente
    pour une consommation immédiate par le sélecteur / recherche instantanée.
    Prend en charge la création et la modification (POST / PUT / PATCH) par les administrateurs.
    """
    section_code = serializers.CharField(source="section.code", read_only=True)
    section_libelle = serializers.CharField(source="section.libelle", read_only=True)
    sens = serializers.IntegerField(source="section.sens", read_only=True)
    sens_libelle = serializers.CharField(source="section.get_sens_display", read_only=True)
    parent_detail = LigneComptableParentSerializer(source="parent", read_only=True)
    menu_sub = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = LigneComptable
        fields = [
            "id",
            "menu_sub",
            "compte",
            "libelle",
            "section",
            "section_code",
            "section_libelle",
            "sens",
            "sens_libelle",
            "parent",
            "parent_detail",
            "actif",
        ]
        read_only_fields = [
            "id",
            "section_code",
            "section_libelle",
            "sens",
            "sens_libelle",
            "parent_detail",
        ]

    def validate(self, attrs):
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        section = attrs.get("section", getattr(self.instance, "section", None))

        # 1. Cohérence parent-section : si un parent est défini, sa section doit correspondre
        if parent is not None and section is not None:
            if parent.section_id != section.id:
                raise serializers.ValidationError(
                    {"parent": f"La ligne parente (section {parent.section.code}) doit appartenir à la même section ({section.code})."}
                )

        # 2. Empêcher une boucle de parenté : une ligne ne peut pas être son propre parent
        if self.instance and parent is not None:
            if parent.id == self.instance.id:
                raise serializers.ValidationError(
                    {"parent": "Une ligne comptable ne peut pas être son propre parent."}
                )

        return attrs



class MouvementSerializer(serializers.ModelSerializer):
    """
    Serializer pour les écritures comptables du Journal G58.
    Intègre les détails de la ligne comptable, de la période et de l'agent.
    Délègue les validations strictes au module services.py.
    """
    ligne_detail = LigneComptableSerializer(source="ligne_comptable", read_only=True)
    saisi_par_username = serializers.CharField(source="saisi_par.username", read_only=True)
    rectifie_par_username = serializers.CharField(source="rectifie_par.username", read_only=True)
    a_ecart = serializers.BooleanField(read_only=True)

    class Meta:
        model = Mouvement
        fields = [
            "id",
            "periode_gestion",
            "ligne_comptable",
            "ligne_detail",
            "saisi_par",
            "saisi_par_username",
            "rectifie_par",
            "rectifie_par_username",
            "date_operation",
            "montant",
            "augmentation",
            "diminution",
            "montant_rectifie",
            "motif_rectification",
            "a_ecart",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "saisi_par",
            "saisi_par_username",
            "rectifie_par",
            "rectifie_par_username",
            "montant_rectifie",
            "a_ecart",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        from .services import (
            valider_periode_active,
            valider_date_operation,
            valider_ligne_comptable,
            verifier_coherence_montants,
        )
        from django.core.exceptions import ValidationError as DjangoValidationError

        instance = self.instance
        periode = attrs.get("periode_gestion", getattr(instance, "periode_gestion", None))
        ligne = attrs.get("ligne_comptable", getattr(instance, "ligne_comptable", None))
        date_op = attrs.get("date_operation", getattr(instance, "date_operation", None))
        montant = attrs.get("montant", getattr(instance, "montant", None))
        aug = attrs.get("augmentation", getattr(instance, "augmentation", 0))
        dim = attrs.get("diminution", getattr(instance, "diminution", 0))

        try:
            valider_periode_active(periode)
            valider_date_operation(periode, date_op)
            valider_ligne_comptable(ligne)
            if montant is not None:
                verifier_coherence_montants(
                    montant=montant,
                    augmentation=aug,
                    diminution=dim,
                    montant_rectifie=None,
                )
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.message_dict if hasattr(e, "message_dict") else e.messages)

        return attrs

    def create(self, validated_data):
        from .services import creer_mouvement
        from django.core.exceptions import ValidationError as DjangoValidationError

        request = self.context.get("request")
        user = request.user if request and request.user.is_authenticated else validated_data.get("saisi_par")

        try:
            return creer_mouvement(
                periode_gestion=validated_data["periode_gestion"],
                ligne_comptable=validated_data["ligne_comptable"],
                saisi_par=user,
                date_operation=validated_data["date_operation"],
                montant=validated_data["montant"],
                augmentation=validated_data.get("augmentation", 0),
                diminution=validated_data.get("diminution", 0),
                motif_rectification=validated_data.get("motif_rectification", ""),
            )
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.message_dict if hasattr(e, "message_dict") else e.messages)

    def update(self, instance, validated_data):
        from .services import modifier_mouvement
        from django.core.exceptions import ValidationError as DjangoValidationError

        try:
            return modifier_mouvement(
                mouvement=instance,
                date_operation=validated_data.get("date_operation"),
                montant=validated_data.get("montant"),
                ligne_comptable=validated_data.get("ligne_comptable"),
                augmentation=validated_data.get("augmentation"),
                diminution=validated_data.get("diminution"),
                motif_rectification=validated_data.get("motif_rectification"),
            )
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.message_dict if hasattr(e, "message_dict") else e.messages)


class RubriqueEncaisseParentSerializer(serializers.ModelSerializer):
    id_encaisse = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        model = RubriqueEncaisseParent
        fields = ["id", "id_encaisse", "libelle"]

    def validate_libelle(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Le libellé de la rubrique d’encaisse est obligatoire.")
        return value

    def create(self, validated_data):
        from django.db.models import Max

        requested = validated_data.get("id_encaisse")
        if requested is None or RubriqueEncaisseParent.objects.filter(id_encaisse=requested).exists():
            max_id = RubriqueEncaisseParent.objects.aggregate(max_value=Max("id_encaisse"))["max_value"] or 0
            requested = max_id + 1
            while RubriqueEncaisseParent.objects.filter(id_encaisse=requested).exists():
                requested += 1
        validated_data["id_encaisse"] = requested
        return super().create(validated_data)

    def update(self, instance, validated_data):
        requested = validated_data.get("id_encaisse")
        if requested is not None and RubriqueEncaisseParent.objects.filter(id_encaisse=requested).exclude(pk=instance.pk).exists():
            raise serializers.ValidationError({"id_encaisse": "Cet identifiant est déjà utilisé."})
        return super().update(instance, validated_data)


class RubriqueEncaisseSerializer(serializers.ModelSerializer):
    parent_libelle = serializers.CharField(source="rubrique_parent.libelle", read_only=True)
    menu_sub = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        model = RubriqueEncaisse
        fields = [
            "id",
            "rubrique_parent",
            "parent_libelle",
            "menu_sub",
            "compte",
            "libelle",
        ]

    def validate_menu_sub(self, value):
        if value <= 0:
            raise serializers.ValidationError("Le numéro d’ordre doit être strictement positif.")
        return value

    def validate_libelle(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Le libellé de la sous-rubrique est obligatoire.")
        return value

    def validate_compte(self, value):
        return value.strip().upper()

    def create(self, validated_data):
        from django.db.models import Max

        requested = validated_data.get("menu_sub")
        if requested is None or RubriqueEncaisse.objects.filter(menu_sub=requested).exists():
            max_menu_sub = RubriqueEncaisse.objects.aggregate(max_value=Max("menu_sub"))["max_value"] or 0
            requested = max_menu_sub + 1
            while RubriqueEncaisse.objects.filter(menu_sub=requested).exists():
                requested += 1
        validated_data["menu_sub"] = requested
        return super().create(validated_data)

    def update(self, instance, validated_data):
        requested = validated_data.get("menu_sub")
        if requested is not None and RubriqueEncaisse.objects.filter(menu_sub=requested).exclude(pk=instance.pk).exists():
            raise serializers.ValidationError({"menu_sub": "Ce numéro d’ordre est déjà utilisé."})
        return super().update(instance, validated_data)


class MouvementEncaisseSerializer(serializers.ModelSerializer):
    """
    Serializer pour les flux physiques de caisse et de coffre (MouvementEncaisse).
    """
    rubrique_detail = RubriqueEncaisseSerializer(source="rubrique_encaisse", read_only=True)
    sens_libelle = serializers.CharField(source="get_sens_display", read_only=True)
    saisi_par_username = serializers.CharField(source="saisi_par.username", read_only=True)
    details_montant = serializers.DictField(write_only=True, required=False, allow_null=True)

    class Meta:
        model = MouvementEncaisse
        fields = [
            "id",
            "periode_gestion",
            "rubrique_encaisse",
            "rubrique_detail",
            "sens",
            "sens_libelle",
            "date_operation",
            "montant",
            "details_montant",
            "saisi_par",
            "saisi_par_username",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "sens_libelle",
            "saisi_par",
            "saisi_par_username",
            "created_at",
            "updated_at",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        detail = getattr(instance, "details_montant", None)
        data["details_montant"] = DetailMontantEncaisseSerializer(detail).data if detail else None
        return data

    def _parse_details_payload(self, payload):
        if payload is None:
            return None
        if not isinstance(payload, dict):
            raise serializers.ValidationError({"details_montant": "Format invalide pour details_montant."})

        type_detail = payload.get("type_detail")
        if type_detail not in {
            DetailMontantEncaisse.TypeDetail.AVANCE_NON_REGULARISEE,
            DetailMontantEncaisse.TypeDetail.CREANCE_VENTE_CONFONDUE,
        }:
            raise serializers.ValidationError({"details_montant": "type_detail doit être AVANCE_NON_REGULARISEE ou CREANCE_VENTE_CONFONDUE."})

        data = {
            "type_detail": type_detail,
            "non_regularise_mois": payload.get("non_regularise_mois"),
            "payee_durant_mois": payload.get("payee_durant_mois"),
            "regularisee_durant_mois": payload.get("regularisee_durant_mois"),
            "a_recouvrer_debut_mois": payload.get("a_recouvrer_debut_mois"),
            "vente_a_credit_durant_mois": payload.get("vente_a_credit_durant_mois"),
            "encaissee_durant_mois": payload.get("encaissee_durant_mois"),
            "non_regularise_fin_mois": payload.get("non_regularise_fin_mois"),
        }

        detail_serializer = DetailMontantEncaisseSerializer(data=data)
        detail_serializer.is_valid(raise_exception=True)
        return detail_serializer.validated_data

    def validate(self, attrs):
        from .services import valider_periode_active, valider_date_operation
        from django.core.exceptions import ValidationError as DjangoValidationError

        instance = self.instance
        periode = attrs.get("periode_gestion", getattr(instance, "periode_gestion", None))
        date_op = attrs.get("date_operation", getattr(instance, "date_operation", None))
        montant = attrs.get("montant", getattr(instance, "montant", None))
        details_payload = attrs.pop("details_montant", serializers.empty)

        try:
            valider_periode_active(periode)
            valider_date_operation(periode, date_op)
            if montant is not None and montant < 0:
                raise serializers.ValidationError({"montant": "Le montant ne peut pas être négatif."})
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.message_dict if hasattr(e, "message_dict") else e.messages)

        if details_payload is not serializers.empty:
            details_data = self._parse_details_payload(details_payload)
            attrs["_details_montant_data"] = details_data
            if details_data is None:
                return attrs

            montant_detail = details_data["non_regularise_fin_mois"]
            attrs["montant"] = montant_detail

        return attrs

    def create(self, validated_data):
        from django.db import transaction

        details_data = validated_data.pop("_details_montant_data", None)
        request = self.context.get("request")
        user = request.user if request and request.user.is_authenticated else validated_data.get("saisi_par")
        validated_data["saisi_par"] = user

        with transaction.atomic():
            mouvement = super().create(validated_data)
            if details_data:
                DetailMontantEncaisse.objects.create(mouvement=mouvement, **details_data)
        return mouvement

    def update(self, instance, validated_data):
        from django.db import transaction

        details_present = "_details_montant_data" in validated_data
        details_data = validated_data.pop("_details_montant_data", None)

        with transaction.atomic():
            mouvement = super().update(instance, validated_data)

            if details_present:
                if details_data is None:
                    DetailMontantEncaisse.objects.filter(mouvement=mouvement).delete()
                else:
                    detail_obj = getattr(mouvement, "details_montant", None)
                    if detail_obj is None:
                        DetailMontantEncaisse.objects.create(mouvement=mouvement, **details_data)
                    else:
                        for key, value in details_data.items():
                            setattr(detail_obj, key, value)
                        detail_obj.save()

        return mouvement


class DetailMontantEncaisseSerializer(serializers.ModelSerializer):
    class Meta:
        model = DetailMontantEncaisse
        fields = [
            "type_detail",
            "non_regularise_mois",
            "payee_durant_mois",
            "regularisee_durant_mois",
            "a_recouvrer_debut_mois",
            "vente_a_credit_durant_mois",
            "encaissee_durant_mois",
            "non_regularise_fin_mois",
        ]

    def validate(self, attrs):
        type_detail = attrs.get("type_detail")
        if type_detail == DetailMontantEncaisse.TypeDetail.AVANCE_NON_REGULARISEE:
            expected = (attrs.get("non_regularise_mois") or 0) + (attrs.get("payee_durant_mois") or 0) - (attrs.get("regularisee_durant_mois") or 0)
        else:
            expected = (attrs.get("a_recouvrer_debut_mois") or 0) + (attrs.get("vente_a_credit_durant_mois") or 0) - (attrs.get("encaissee_durant_mois") or 0)

        if expected < 0:
            raise serializers.ValidationError({"non_regularise_fin_mois": "Le montant final ne peut pas être négatif."})

        attrs["non_regularise_fin_mois"] = expected
        return attrs
