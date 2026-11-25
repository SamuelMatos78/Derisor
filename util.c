#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include "util.h"
#include "elements.h"


void ini(List *list) {
    list->start = NULL;
    list->lenght = 0;
}

void add(List *list, const void *data, size_t size) {

    Node *novo = malloc(sizeof(Node));
    if (novo == NULL)
        return;

    novo->data = malloc(size);

    if (novo->data == NULL) {
        free(novo);
        return;
    }

    memcpy(novo->data, data, size);
    novo->next = NULL;

    if (list->start == NULL) {
        list->start = novo;
    } else {
        Node *atual = list->start;

        while (atual->next != NULL)
            atual = atual->next;

        atual->next = novo;
    }

    list->lenght++;
}

void *get(const List *list, int index) {

    if (index < 0 || index >= list->lenght)
        return NULL;

    Node *atual = list->start;

    for (int i = 0; i < index; i++)
        atual = atual->next;

    return atual->data;
}

void remove_at(List *list, int index) {

    if (index < 0 || index >= list->lenght)
        return;

    Node *remover;

    if (index == 0) {
        remover = list->start;
        list->start = remover->next;
    } else {
        Node *anterior = list->start;

        for (int i = 0; i < index - 1; i++)
            anterior = anterior->next;

        remover = anterior->next;
        anterior->next = remover->next;
    }

    free(remover->data);
    free(remover);

    list->lenght--;
}

int tam(const List *list) {
    return list->lenght;
}

void clear(List *list) {

    Node *atual = list->start;

    while (atual != NULL) {
        Node *proximo = atual->next;

        free(atual->data);
        free(atual);

        atual = proximo;
    }

    list->start = NULL;
    list->lenght = 0;
}
